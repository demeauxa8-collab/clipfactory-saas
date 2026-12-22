"""Where the speaker's face is, so that the 9:16 crop always holds it.

The crop keeps about a third of a 16:9 picture. Its centre used to be one number per
shot, guessed by a language model from a few frames: the camera moved, the source cut
to another angle, and the speaker left the picture. Here faces are measured, a few
times per second, by Apple's Vision framework through a small tool of ours
(``native/facemap``), and only on the shots a clip is made of.

The tool measures; this module decides where the source changes camera, which face is
the same person from frame to frame, who speaks, and which crop holds them. It is all
arithmetic on the tool's JSON, so it is tested without a Mac.

Having no map is a normal state: on Linux, before the tool is built, when it fails or
takes too long, ``map_faces`` answers None and the clip is framed as it was before.

Times are in seconds of the source for callers, in ms inside. Places are shares of the
picture, origin top left.
"""

from __future__ import annotations

import json
import math
import os
from bisect import bisect_right
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from itertools import pairwise
from statistics import mean, median

import structlog

from ..models import TranscriptWord
from ..settings import get_settings
from .crop_path import TICK_MS, Tick, center_at, follow
from .edl import CropSpan
from .ffmpeg import FFmpegError, _run

log = structlog.get_logger()

# Frames looked at per second. A syllable opens the mouth for about 150 ms.
SAMPLES_PER_SECOND = 6
_STEP_MS = 1000 / SAMPLES_PER_SECOND
# A shot still grows by its pre-roll and post-roll after it was looked at.
MARGIN_SECONDS = 0.5
# Seconds the tool may take: it runs at 10 to 20 times real time on the Mac Studio.
_LIMIT_BASE, _LIMIT_PER_SECOND = 5.0, 0.25

# --- cuts of the source ---------------------------------------------------------
# A cut changes the brightness of the whole picture (0 to 255) at once, far more than
# the frames around it do: a pan or a scrolling page changes as much, but steadily.
_CUT_AMOUNT, _CUT_RATIO = 12.0, 4.0
# Faces that all change place between two samples this close: a cut in a dissolve, or
# between two pictures of the same brightness.
_SWAP_MS = 1000
# From one frame to the next, a face that jumps by this share of its width, or changes
# size by this ratio, did not move: the source cut inside the same decor.
_NEXT_FRAME_MS, _JUMP_REACH, _JUMP_SIZE = 60, 0.2, 1.15

# --- the same face --------------------------------------------------------------
# How far a face travels between two samples, in widths of itself, growing with the
# time it was not seen; and how much its size changes.
_REACH, _REACH_PER_SECOND, _REACH_MAX = 0.5, 1.5, 1.5
_SIZE_RATIO = 1.5

# --- who matters ----------------------------------------------------------------
# Under this share of the height of the picture, someone in a crowd: found in one frame
# and missed in the next, and nobody a crop could show.
_SMALLEST = 0.05
# Height of a face x share of the time it is seen: less is somebody passing by.
_PASSING = 0.02
# A face under this share of the largest one belongs to the background. The lips of so
# small a face also shake in the measure as much as if it spoke.
_BACKGROUND = 0.55
# Lips are compared between samples at most this far apart, and on at least so many.
_LIPS_GAP_MS, _LIPS_PAIRS = 1.5 * _STEP_MS, 4
# Only a mouth that moves this many times more than any other settles who speaks.
_CLEARLY = 1.6

# --- the crop -------------------------------------------------------------------
_CANVAS = 9 / 16
# Room kept between an eye and the edge of the crop, as a share of its width.
_EYE_ROOM = 0.10
# Where the eyes are in a picture without any: what a camera operator would choose.
_EYE_LINE = 0.40
# A face not seen for this long is not waited for: the crop is free to stay or to go.
_STALE_MS = 1.5 * _STEP_MS
# How much a place without anybody pulls the crop to its middle, next to a face.
_NOBODY = 0.2
# Nobody recognises a face in a picture this short: a flash, a frame of a transition.
_FLASH_MS = 60
# Under this share of the height of the picture, a face says little on a phone.
_SMALL_FACE = 0.12
# A face this large, for this share of the time, is what the picture is about.
_PORTRAIT_HEIGHT, _PORTRAIT_PRESENCE = 0.15, 0.6

# Everything ``FaceMap.describe`` can say.
NOT_LOOKED_AT, NO_FACE, FACE, SMALL_FACE = "not looked at", "no face", "face", "face small"
TWO_PEOPLE, GROUP = "two people", "group"


class _BadReport(ValueError):
    """The tool answered something this module does not understand."""


@dataclass(frozen=True)
class Face:
    x: float
    y: float
    width: float
    height: float
    eyes: tuple[tuple[float, float], ...] = ()  # both, or none
    mouth: float | None = None  # opening of the lips, as a share of the face height

    @property
    def center_x(self) -> float:
        return self.x + self.width / 2

    @property
    def eye_y(self) -> float:
        # Measured on real faces: the eyes are at 30 % of the box.
        return mean(y for _, y in self.eyes) if self.eyes else self.y + 0.3 * self.height

    @property
    def eye_span(self) -> tuple[float, float]:
        """From one eye to the other; the middle of the face when they are unknown."""
        if self.eyes:
            return min(x for x, _ in self.eyes), max(x for x, _ in self.eyes)
        return self.x + 0.3 * self.width, self.x + 0.7 * self.width

    @property
    def look_x(self) -> float:
        """Where the crop looks: between the eyes. On a profile this is the front of the
        face, which leaves room on the side it looks to."""
        return mean(self.eye_span)


@dataclass(frozen=True)
class Sample:
    ms: float
    faces: tuple[Face, ...]


@dataclass
class Track:
    """One face followed from sample to sample, between two cuts of the source."""

    number: int
    seen: list[tuple[float, Face]] = field(default_factory=list)

    def between(self, start: float, end: float) -> list[tuple[float, Face]]:
        return [(ms, face) for ms, face in self.seen if start <= ms <= end]


@dataclass(frozen=True)
class Scene:
    """What one camera of the source shows, between two cuts (or window edges)."""

    start: float
    end: float
    samples: tuple[Sample, ...]
    tracks: tuple[Track, ...]


@dataclass(frozen=True)
class FaceFraming:
    """The one fixed crop that holds the speaker best during a window."""

    center_x: float
    eye_y: float
    face_height: float
    movement: float  # how far the face travels sideways, in shares of the picture
    people: int  # visible at the same time, background left out
    presence: float  # share of the samples where the speaker is seen
    held: float  # share of those where this crop holds both eyes

    @property
    def fixed_crop_holds(self) -> bool:
        return self.held == 1.0

    @property
    def is_portrait(self) -> bool:
        return self.face_height >= _PORTRAIT_HEIGHT and self.presence >= _PORTRAIT_PRESENCE


# --- reading the tool's answer --------------------------------------------------


def _face(raw: dict) -> Face:
    x, y, width, height = (float(value) for value in raw["box"])
    if not (width > 0 and height > 0 and all(map(math.isfinite, (x, y, width, height)))):
        raise _BadReport("a face without a size")
    eyes = tuple((float(ex), float(ey)) for ex, ey in raw.get("eyes") or ())
    mouth = raw.get("mouth")
    return Face(x, y, width, height, eyes if len(eyes) == 2 else (),
                None if mouth is None else float(mouth))


def _is_cut(change: dict) -> bool:
    amount = float(change["amount"])
    return amount >= max(_CUT_AMOUNT, _CUT_RATIO * float(change["usual"]))


# --- following faces ------------------------------------------------------------


def _change(old: Face, new: Face, tall: float) -> tuple[float, float]:
    """How far a face went, in widths of itself, and how much its size changed.
    ``tall`` is the height of the picture in widths of it."""
    travel = math.hypot(
        new.center_x - old.center_x,
        (new.y + new.height / 2 - old.y - old.height / 2) * tall,
    ) / max(old.width, new.width)
    return travel, max(old.height / new.height, new.height / old.height)


def _mismatch(old: Face, new: Face, gap_ms: float, tall: float) -> float | None:
    """How unlike the same face these two are; None when they cannot be."""
    travel, size = _change(old, new, tall)
    reach = min(_REACH_MAX, _REACH + _REACH_PER_SECOND * gap_ms / 1000)
    return None if travel > reach or size > _SIZE_RATIO else travel + math.log(size)


def _follow(samples: Sequence[Sample], tall: float) -> list[Track]:
    """Give every face a number it keeps for as long as this camera shows it.

    A face missed on a few samples keeps its number, and so does one that comes back
    where it was: a speaker who turns away for a second is still the speaker.
    """
    tracks: list[Track] = []
    for sample in samples:
        pairs = sorted(
            (cost, track.number, index)
            for index, face in enumerate(sample.faces)
            for track in tracks
            if (cost := _mismatch(track.seen[-1][1], face, sample.ms - track.seen[-1][0], tall))
            is not None
        )
        matched: dict[int, int] = {}
        for _, number, index in pairs:
            if index not in matched and number not in matched.values():
                matched[index] = number
        for index, face in enumerate(sample.faces):
            if index not in matched:
                matched[index] = len(tracks)
                tracks.append(Track(len(tracks)))
            tracks[matched[index]].seen.append((sample.ms, face))
    return tracks


def _faces_swapped(before: Sample, after: Sample, tall: float) -> bool:
    """Every face changed place at once: another camera, though the light is the same."""
    gap = after.ms - before.ms
    if gap > _SWAP_MS:
        return False

    def same(old: Face, new: Face) -> bool:
        if gap > _NEXT_FRAME_MS:
            return _mismatch(old, new, gap, tall) is not None
        travel, size = _change(old, new, tall)
        return travel <= _JUMP_REACH and size <= _JUMP_SIZE

    if any(same(old, new) for old in before.faces for new in after.faces):
        return False
    # Someone in the background who shows up alone is not a new camera.
    heights = [max(face.height for face in sample.faces) for sample in (before, after)]
    return min(heights) >= max(_SMALL_FACE, _BACKGROUND * max(heights))


def _scenes(window: dict, tall: float) -> list[Scene]:
    """Split one window of the report where the source changes camera."""
    start, end = float(window["start_ms"]), float(window["end_ms"])
    samples = [
        Sample(float(frame["ms"]), tuple(
            face for face in map(_face, frame["faces"]) if face.height >= _SMALLEST
        ))
        for frame in window["frames"]
    ]
    # Between the last frame of one camera and the first of the next.
    cuts = {
        (float(change["before_ms"]) + float(change["ms"])) / 2
        for change in window["changes"] if _is_cut(change)
    }
    with_faces = [sample for sample in samples if sample.faces]
    for before, after in pairwise(with_faces):
        if (
            not any(before.ms < cut < after.ms for cut in cuts)
            and _faces_swapped(before, after, tall)
        ):
            cuts.add((before.ms + after.ms) / 2)
    edges = [start, *sorted(cut for cut in cuts if start < cut < end), end]
    scenes = []
    for first, last in pairwise(edges):
        inside = tuple(s for s in samples if first <= s.ms < last or s.ms == last == end)
        scenes.append(Scene(first, last, inside, tuple(_follow(inside, tall))))
    return scenes


# --- the map --------------------------------------------------------------------


@dataclass(frozen=True)
class FaceMap:
    """Faces measured in some windows of one source. See the module's docstring."""

    aspect: float  # width / height of the picture
    windows: tuple[tuple[Scene, ...], ...]
    words: tuple[tuple[float, float], ...]  # when someone speaks, in ms

    @classmethod
    def from_report(cls, report: dict, words: Iterable[TranscriptWord]) -> FaceMap:
        """Raises ``ValueError`` when the report is not what the tool writes."""
        try:
            aspect = float(report["width"]) / float(report["height"])
            windows = tuple(tuple(_scenes(w, 1 / aspect)) for w in report["windows"])
        except (KeyError, TypeError, IndexError, ZeroDivisionError) as exc:
            raise _BadReport(f"unreadable report: {type(exc).__name__}") from exc
        return cls(aspect, windows, tuple((w.start * 1000, w.end * 1000) for w in words))

    def joined(self, other: FaceMap) -> FaceMap:
        return FaceMap(self.aspect, self.windows + other.windows, self.words)

    @property
    def crop_width(self) -> float:
        """Share of the picture a 9:16 crop of its full height keeps."""
        return min(1.0, _CANVAS / self.aspect)

    def covers(self, start: float, end: float) -> bool:
        return bool(self._window(start, end))

    def cuts(self, start: float, end: float) -> list[float]:
        """When the source changes camera strictly inside the window."""
        return [scene.start / 1000 for scene in self._scenes_between(start, end)[1:]]

    def framing(self, start: float, end: float) -> FaceFraming | None:
        """The fixed crop that holds the speaker best, None when no face is seen."""
        scenes = self._scenes_between(start, end)
        seen = [face for scene in scenes
                if (speaker := self._speaker(scene, start * 1000, end * 1000)) is not None
                for _, face in speaker.between(start * 1000, end * 1000)]
        if not seen:
            return None
        looked = sum(start * 1000 <= sample.ms <= end * 1000
                     for scene in scenes for sample in scene.samples)
        ranges = [self._holding(face) for face in seen]
        center = _most_held(ranges, median(face.look_x for face in seen))
        ordered = sorted(face.look_x for face in seen)
        tail = len(ordered) // 20
        return FaceFraming(
            center_x=center,
            eye_y=median(face.eye_y for face in seen),
            face_height=median(face.height for face in seen),
            movement=ordered[-1 - tail] - ordered[tail],
            people=self._people(start, end),
            presence=len(seen) / looked,
            held=sum(low <= center <= high for low, high in ranges) / len(ranges),
        )

    def track(self, start: float, end: float) -> tuple[CropSpan, ...]:
        """The crop that follows the speaker, a little before and after the window.

        Still when it can be, gliding when it has to, jumping only where the source
        changes camera (crop_path.py). Empty when no face is seen in the window.
        """
        if self.framing(start, end) is None:
            return ()
        first = max(start - MARGIN_SECONDS, self._window(start, end)[0].start / 1000)
        last = min(end + MARGIN_SECONDS, self._window(start, end)[-1].end / 1000)
        ticks: list[Tick] = []
        faces: list[Face | None] = []
        for scene in self._scenes_between(first, last):
            # The words of the shot tell who speaks, also just before and after them.
            speaker = self._speaker(
                scene, max(start * 1000, scene.start), min(end * 1000, scene.end)
            ) or self._speaker(scene, scene.start, scene.end)
            for tick, face in self._ticks(
                speaker.seen if speaker else [],
                max(first * 1000, scene.start), min(last * 1000, scene.end),
                cut=bool(ticks),
            ):
                ticks.append(tick)
                faces.append(face)
        stretches = follow(ticks, crop_width=self.crop_width)
        ends = [index for index, _ in stretches[1:]] + [len(ticks)]
        return tuple(
            CropSpan(
                # Two instants less than a millisecond apart are the same one.
                tuple({round(ms): round(center, 5) for ms, center in keys}.items()),
                self._eyes(ticks[index:stop], faces[index:stop], keys),
                _height(faces[index:stop]),
            )
            for (index, keys), stop in zip(stretches, ends, strict=True)
        )

    def describe(self, start: float, end: float) -> str:
        """What the window shows, in a few closed words an editor model can read:
        ``no face``, or ``face`` / ``face small``, then ``two people`` / ``group``."""
        if not self.covers(start, end):
            return NOT_LOOKED_AT
        framing = self.framing(start, end)
        if framing is None or framing.presence < 0.5:
            return NO_FACE
        words = [SMALL_FACE if framing.face_height < _SMALL_FACE else FACE]
        if framing.people > 1:
            words.append(TWO_PEOPLE if framing.people == 2 else GROUP)
        return ", ".join(words)

    # --- inside

    def _window(self, start: float, end: float) -> tuple[Scene, ...]:
        """The analysis that covers these seconds entirely, or nothing."""
        return next((
            scenes for scenes in self.windows
            if scenes[0].start <= start * 1000 + 1 and scenes[-1].end >= end * 1000 - 1
        ), ())

    def _scenes_between(self, start: float, end: float) -> list[Scene]:
        return [scene for scene in self._window(start, end)
                if scene.start < end * 1000 and scene.end > start * 1000]

    def _ticks(
        self, seen: list[tuple[float, Face]], start: float, end: float, *, cut: bool
    ) -> Iterable[tuple[Tick, Face | None]]:
        """What there is to follow in one scene, at regular instants."""
        steps = int((end - start) / TICK_MS)
        weight = (end - start) / TICK_MS / (steps + 1)
        for index in range(steps + 1):
            ms = start + index * (end - start) / max(1, steps)
            near = min(seen, key=lambda item: abs(item[0] - ms), default=None)
            opens = cut and index == 0
            if end - start < _FLASH_MS or (near and abs(near[0] - ms) > _STALE_MS):
                yield Tick(ms, None, cut=opens), None
            elif near is None:
                # A place without anybody: its middle, unless the crop is well where it is.
                yield Tick(ms, 0.5, weight=_NOBODY * weight, cut=opens), None
            else:
                low, high = self._holding(near[1])
                yield Tick(ms, near[1].look_x, low, high, weight, opens), near[1]

    def _eyes(
        self, ticks: Sequence[Tick], faces: Sequence[Face | None],
        keys: Sequence[tuple[float, float]],
    ) -> tuple[float, float]:
        """Where the eyes are in the cropped picture, on average."""
        places = [
            (0.5 + (face.look_x - center_at(keys, tick.ms)) / self.crop_width, face.eye_y)
            for tick, face in zip(ticks, faces, strict=True) if face is not None
        ]
        if not places:
            return 0.5, _EYE_LINE
        x, y = (median(axis) for axis in zip(*places, strict=True))
        return round(min(1.0, max(0.0, x)), 4), round(min(1.0, max(0.0, y)), 4)

    def _holding(self, face: Face) -> tuple[float, float]:
        """The crop centres that keep both eyes in the picture, off its edges."""
        left, right = face.eye_span
        reach = self.crop_width * (0.5 - _EYE_ROOM)
        if right - left > 2 * reach:  # a face wider than the crop: its middle
            return (left + right) / 2, (left + right) / 2
        return right - reach, left + reach

    def _people(self, start: float, end: float) -> int:
        counts = []
        for scene in self._scenes_between(start, end):
            for sample in scene.samples:
                if start * 1000 <= sample.ms <= end * 1000 and sample.faces:
                    largest = max(face.height for face in sample.faces)
                    counts.append(sum(
                        face.height >= _BACKGROUND * largest for face in sample.faces
                    ))
        return round(median(counts)) if counts else 0

    def _speaker(self, scene: Scene, start: float, end: float) -> Track | None:
        """The face to hold while ``scene`` is on screen: the one whose mouth moves
        during the words, else the largest, most central and most present one."""
        looked = sum(start <= sample.ms <= end for sample in scene.samples)
        height: dict[int, float] = {}
        for track in scene.tracks:
            seen = track.between(start, end)
            if seen and len(seen) / looked * (
                tall := median(face.height for _, face in seen)
            ) >= _PASSING:
                height[track.number] = tall
        if not height:
            return None
        near = [track for track in scene.tracks
                if height.get(track.number, 0) >= _BACKGROUND * max(height.values())]
        if len(near) > 1:
            # The words of the shot first; the whole scene when they are too few to tell.
            for first, last in ((start, end), (scene.start, scene.end)):
                moving = sorted(((self._lips(track, first, last), track.number)
                                 for track in near), reverse=True)
                if moving[0][0] > _CLEARLY * moving[1][0]:
                    near = [track for track in near if track.number == moving[0][1]]
                    break

        def prominence(track: Track) -> float:
            seen = track.between(start, end)
            aside = abs(median(face.center_x for _, face in seen) - 0.5)
            return len(seen) * height[track.number] * (1 - aside)

        return max(near, key=prominence)

    def _lips(self, track: Track, start: float, end: float) -> float:
        """How much the lips move from one sample to the next while someone speaks."""
        moves = [
            abs(new.mouth - old.mouth)
            for (then, old), (now, new) in pairwise(track.seen)
            if old.mouth is not None and new.mouth is not None
            and start <= then and now <= end and now - then <= _LIPS_GAP_MS
            and self._spoken((then + now) / 2)
        ]
        return median(moves) if len(moves) >= _LIPS_PAIRS else 0.0

    def _spoken(self, ms: float) -> bool:
        index = bisect_right(self.words, (ms, math.inf)) - 1
        return index >= 0 and ms <= self.words[index][1]


def _height(faces: Sequence[Face | None]) -> float:
    """How tall the followed face is, 0 when nobody is seen."""
    heights = [face.height for face in faces if face is not None]
    return round(min(1.0, median(heights)), 4) if heights else 0.0


def _most_held(ranges: Sequence[tuple[float, float]], middle: float) -> float:
    """The point inside the most ranges, the closest to ``middle`` among those."""
    points = {middle, *(edge for bounds in ranges for edge in bounds)}
    return min(points, key=lambda p: (
        -sum(low <= p <= high for low, high in ranges), abs(p - middle)
    ))


# --- running the tool -----------------------------------------------------------


def _merge(windows: Iterable[tuple[float, float]]) -> list[tuple[float, float]]:
    """Join windows that touch: a frame is never decoded twice."""
    merged: list[tuple[float, float]] = []
    for start, end in sorted(windows):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    return merged


async def map_faces(
    source: str,
    windows: Iterable[tuple[float, float]],
    *,
    words: Sequence[TranscriptWord],
    duration: float,
) -> FaceMap | None:
    """Look for faces in ``windows`` (seconds), a little wider than asked.

    None when the tool is missing, slow or wrong: never a reason to lose a clip.
    """
    tool = get_settings().facemap_bin
    if not os.access(tool, os.X_OK):
        log.info("face_map.unavailable", reason="tool_not_built")
        return None
    wide = _merge(
        (max(0.0, start - MARGIN_SECONDS), min(duration, end + MARGIN_SECONDS))
        for start, end in windows
    )
    seconds = sum(end - start for start, end in wide)
    command = [tool, "--fps", str(SAMPLES_PER_SECOND), "--ffmpeg", get_settings().ffmpeg_bin]
    for start, end in wide:
        command += ["--window", f"{start * 1000:.0f}:{end * 1000:.0f}"]
    try:
        code, answer, errors = await _run(
            [*command, source], timeout_seconds=_LIMIT_BASE + _LIMIT_PER_SECOND * seconds
        )
        if code:
            raise _BadReport(errors.strip().splitlines()[-1] if errors.strip() else f"exit {code}")
        return FaceMap.from_report(json.loads(answer), words)
    except (FFmpegError, ValueError) as exc:
        log.warning("face_map.unavailable", reason=str(exc)[:200])
        return None
