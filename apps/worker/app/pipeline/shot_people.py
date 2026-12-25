"""The people of a source: when each of them is on screen, speaks, listens and reacts.

``persons_of`` reads the same measures as the map and answers, for everybody who matters, what
an editor looks for to put them forward: how long they are seen and heard, the shots where they
are alone and turned to the camera, their strongest faces, and the shots they share with
somebody. shot_names.py says what they are called, shot_picks.py finds the right one of these
pictures for a moment of a clip.

A silence is a stretch where their lips stay still, or their mouth open for a laugh, and where
nothing that is heard is theirs. It may be shown under the words of somebody else without a lie.
When it is not sure who speaks, the lips have to be stiller than that.

An expression is measured against the usual face of the same person in the same camera: how wide
the mouth is, how far its corners go up, how open the mouth and the eyes are, where the eyebrows
are. On 128 faces labelled by eye in two talks, 22 of the 23 smiles it tells are smiles, and 42
of the 43 faces it says do not smile do not. It says nothing of the 62 others, and 15 of them
smile: they carry a warning. In a third talk 23 of 26 smiles are right, the others look down.
How strong a face is agrees with the eye only a little (rank correlation of 0.5 and 0.2). It
ranks the faces, it does not judge them.

Times are in ms inside, in seconds in what is answered.
"""

from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from itertools import pairwise
from statistics import fmean, median
from typing import Any

from .face_map import Face
from .shot_cameras import Sitter, View, cuts_between, joined, unlike
from .shot_frames import Extent, Head, Picture, together
from .shot_reading import LEAST_FACES, Reading, Span, closed_eyes, heads_of, letter, measure
from .shot_writing import LAID, Writing

# --- who matters ----------------------------------------------------------------
# Seen for this many seconds and for this share of the time of the most seen one, or heard.
_SEEN, _SEEN_SHARE, _HEARD = 2.0, 0.02, 3.0
# --- a face ---------------------------------------------------------------------
_LEAST_TALL = 50  # pixels of face under which the points of a face are noise
_LEAST_LOOKS = 60  # pictures of somebody in a camera that make their usual face
_WITHIN_MS = 320  # an expression is averaged over this much on each side
_SMILES, _SMILES_NOT = 2.5, -0.9
# Corners of the mouth wider or higher by this much for a smile, since a mouth a little open is
# none; narrower or lower by as much to say that there is none.
_CORNERS = 0.4
# Somebody whose mouth is usually this open in a camera laughs there most of the time, or never
# closes it: nothing says what their calm face is, an ordinary smile looks like less than usual.
_CALM = 0.07
# A mouth open by this much may laugh: it is not said to be serious. Between two of their own
# words it is one stopped on a word, not a silence.
_PARTED = 0.05
# The nose off the middle of the eyes, in distances between them. Judged on 104 faces.
FACING, THREE_QUARTERS = 0.18, 0.45
# The pupils follow the head by this much when somebody keeps looking at the same place; what
# is left says where they look. Judged on two dozen large faces only.
_WITH_THE_HEAD, _LENS, _ASIDE = 0.58, 0.022, 0.04
# Eyes less open than this share of their usual opening look down. Of 24 pictures of a talk, the
# five that do are under it, and one that does not.
_AWAKE = 0.75
# --- a silence ------------------------------------------------------------------
# How much the opening of the mouth changes from one step of 160 ms to the next, in heights of
# the face. Under the first value for the faces an eye chose as silent. In 5 to 8 % of the speech
# too, so the voice has to agree. During a doubt the lips have to be stiller: of twenty faces
# looked at between the two values, five were saying a word nobody had given them.
_CELL_MS, _AROUND_CELLS, _STILL, _VERY_STILL = 160.0, 2, 0.016, 0.008
# Somebody who laughs keeps the mouth open and moves it more, and even a word closes it for an
# instant: it stays open that long in 0 to 3 % of the speech, in a tenth of some silences, and
# all it shows then is a laugh.
_OPEN, _LAUGHS = 0.10, 0.025
_LEAST_QUIET_MS, _GAP_CELLS = 640, 2
_OPENS = 0.03  # a mouth that opens this much at the very end is about to speak
_EDGE_MS, _CUT_MS = 80, 40  # taken off a silence at its ends: inside a shot, and at its cuts
# The mouth opens before the voice comes, and closes after it: steps of a tenth of a second.
_BREATH_IN, _BREATH_OUT = 2, 1
_NOBODY = -2  # nobody speaks; -1 is a voice nobody on screen owns
_ANSWERS_MS = 500.0  # somebody is listened to when they are heard this near
_LISTENS = 0.5  # share of a silence with somebody else to hear
_MOMENT_APART_MS = 1600  # between two moments of the same silence
# --- what is kept ---------------------------------------------------------------
_FACING_MOST, _FACING_APART = 12, 15.0
_STRONG, _STRONG_MOST, _STRONG_APART = 1.8, 24, 5.0
_BEFORE_MS, _AFTER_MS = 1200, 1800  # around the instant that was chosen
_TALKS = 0.2  # share of a stretch with their own voice in it

SMILE_NEVER = "sourit : jamais sur une phrase cruelle, un aveu ou une souffrance"
UNSURE_NEVER = ("expression non reconnue, peut-être un sourire : jamais sur une phrase cruelle, "
                "un aveu ou une souffrance sans l'avoir regardée")


# --- a face, picture by picture -------------------------------------------------


@dataclass(frozen=True)
class Look:
    """What one picture says of a face, along the line of its eyes."""

    ms: float
    turned: float  # 0 facing the camera; more to the right of the picture
    gaze: float | None  # 0 looking into the lens, or very near it
    shape: tuple[float, ...]  # width and lift of the mouth, its opening, the lids, the brows


def look(ms: float, face: Face, aspect: float) -> Look | None:
    if len(face.eyes) < 2 or not face.lips or not face.brows or face.nose is None \
            or face.lids is None or face.mouth is None:
        return None
    (x0, y0), (x1, y1) = face.eyes
    apart = math.hypot((x1 - x0) * aspect, y1 - y0)
    if apart <= 0:
        return None
    ux, uy = (x1 - x0) * aspect / apart, (y1 - y0) / apart
    middle = (x0 + x1) / 2, (y0 + y1) / 2

    def along(point: Sequence[float], origin: Sequence[float] = middle) -> float:
        return (point[0] - origin[0]) * aspect * ux + (point[1] - origin[1]) * uy

    def down(point: Sequence[float]) -> float:
        return (point[1] - middle[1]) * ux - (point[0] - middle[0]) * aspect * uy

    left, right, top, bottom = face.lips
    turned = along(face.nose) / apart
    gaze = None
    if face.pupils:
        gaze = fmean(along(pupil, eye) for pupil, eye in zip(
            face.pupils, face.eyes, strict=True)) / apart + _WITH_THE_HEAD * turned
    return Look(ms, turned, gaze, (
        (along(right) - along(left)) / face.height,
        ((down(top) + down(bottom)) - (down(left) + down(right))) / 2 / face.height,
        face.mouth, fmean(face.lids), -fmean(map(down, face.brows)) / face.height,
    ))


Usual = tuple[tuple[float, float], ...]  # the middle and the spread of every measure


def _usual_of(looks: Sequence[Look]) -> Usual | None:
    if len(looks) < _LEAST_LOOKS:
        return None
    out = []
    for values in zip(*(seen.shape for seen in looks), strict=True):
        middle = median(values)
        out.append((middle, max(1e-3, 1.48 * median(abs(v - middle) for v in values))))
    return tuple(out)


def _far(looks: Sequence[Look], usual: Usual) -> list[float]:
    """How far from their usual face, in spreads of it, for each measure."""
    return [(fmean(values) - middle) / spread for values, (middle, spread) in zip(
        zip(*(seen.shape for seen in looks), strict=True), usual, strict=True)]


def _mouth(looks: Sequence[Look], usual: Usual) -> tuple[float, float]:
    """How far the corners of the mouth are from usual, and how much of a smile that makes."""
    wide, lift, opened, lids, _ = (max(-3.0, min(3.0, value)) for value in _far(looks, usual))
    corners = wide + lift
    total = corners + opened - lids
    return corners, total if corners >= _CORNERS else min(total, 0.0)


def force(looks: Sequence[Look], usual: Usual) -> float:
    """From 0, their usual face, to 4."""
    return math.sqrt(fmean(max(-4.0, min(4.0, value)) ** 2 for value in _far(looks, usual)))


def mood(looks: Sequence[Look], usual: Usual | None) -> str:
    """"sourit" or "sans sourire" for somebody who says nothing, when it is clear."""
    if usual is None or not looks:
        return ""
    (corners, smile), opened = _mouth(looks, usual), fmean(seen.shape[2] for seen in looks)
    if smile >= _SMILES or opened >= _OPEN:
        return "sourit"
    calm = usual[2][0] < _CALM and opened < _PARTED
    return "sans sourire" if calm and corners <= -_CORNERS and smile <= _SMILES_NOT else ""


def _away(looks: Sequence[Look], awake: float) -> float | None:
    """How far somebody is from looking at us with their eyes open; None from the side."""
    turned = abs(median(seen.turned for seen in looks))
    if turned > THREE_QUARTERS:
        return None
    gazes = [seen.gaze for seen in looks if seen.gaze is not None]
    aside = min(3 * _ASIDE, abs(fmean(gazes))) if gazes else 3 * _ASIDE
    down = fmean(seen.shape[3] for seen in looks) < awake
    return max(0.0, turned - 0.5 * FACING) + 0.5 * aside + (0.15 if down else 0.0)


# --- scenes ---------------------------------------------------------------------


def find_scenes(reading: Reading) -> list[int]:
    """The scene of every camera: the cameras that film the same moment of the same place.

    They answer each other all the time, or show the same people dressed the same and come back
    to each other. Pictures of somebody taken elsewhere, in other clothes, are another scene."""
    seats: dict[int, dict[int, Any]] = defaultdict(dict)
    for seat in reading.seats:
        if seat.sitters and seat.person >= 0:
            seats[seat.camera][seat.person] = seat
    pairs = []
    for (one, other), times in cuts_between(reading.views).items():
        gaps = [unlike(seats[one][who].colours, seats[other][who].colours)
                for who in seats[one].keys() & seats[other].keys()]
        gap = min((gap for gap in gaps if gap is not None), default=1.5)
        # One cut is enough between two pictures of somebody whose clothes are the very same.
        if gap <= 2.0 and times >= (1 if gap <= 0.3 else 2 if gap <= 1.0 else 4):
            pairs.append((one, other))
    order: dict[int, int] = {}
    return [order.setdefault(place, len(order))
            for place in joined(len(reading.cameras), pairs)]


# --- silences -------------------------------------------------------------------


class _Voices:
    """When each person may be speaking."""

    def __init__(self, reading: Reading) -> None:
        self._heard = reading.heard
        size = len(reading.heard)
        self._who: list[int] = [_NOBODY] * size
        for start, end, who in reading.turns:
            self._mark(start, end, who)
        self._doubt = [False] * size
        for start, end in reading.doubts:
            for step in self._steps(start, end):
                self._doubt[step] = True

    def _steps(self, start: float, end: float) -> Iterable[int]:
        step = self._heard.step(start)
        while step is not None and step < len(self._heard) and self._heard.times[step] < end:
            yield step
            step += 1

    def _mark(self, start: float, end: float, who: int) -> None:
        for step in self._steps(start, end):
            self._who[step] = who

    def says(self, who: int, ms: float) -> bool | None:
        """Does this person speak around this instant? None when it may be them."""
        step = self._heard.step(ms)
        if step is None:
            return None
        near = range(max(0, step - _BREATH_OUT), min(len(self._heard), step + _BREATH_IN + 1))
        spoken = [k for k in near if self._heard.speech[k]]
        if any(self._who[k] == who for k in spoken):
            return True
        # A doubt is a doubt for everybody: the voice given to one may be the one of the other.
        return None if any(self._doubt[k] for k in spoken) else False

    def others(self, who: int, ms: float) -> bool:
        """Is somebody else heard around this instant?"""
        return any(self._heard.speech[k] and self._who[k] not in (who, _NOBODY)
                   for k in self._steps(ms - _ANSWERS_MS, ms + _ANSWERS_MS))

    def share(self, who: int | None, start: float, end: float) -> float:
        """How much of this stretch is the voice of ``who``, or of anybody else for None."""
        steps = list(self._steps(start, end))
        if not steps:
            return 0.0
        return sum(self._heard.speech[k] and (self._who[k] == who if who is not None else True)
                   for k in steps) / len(steps)


def _silences(view: View, sitter: Sitter, who: int, voices: _Voices) -> list[Span]:
    """When somebody keeps their mouth still, or open for a laugh, and is not heard, in ms."""
    cells: dict[int, list[float]] = defaultdict(list)
    for ms, face in sitter.faces:
        if face.mouth is not None:
            cells[int((ms - view.start) // _CELL_MS)].append(face.mouth)
    opening = {cell: fmean(values) for cell, values in cells.items()}
    numbers = sorted(opening)
    moves = {b: abs(opening[b] - opening[a]) for a, b in pairwise(numbers)
             if b - a <= _GAP_CELLS}

    def still(cell: int) -> bool:
        ms = view.start + (cell + 0.5) * _CELL_MS
        says = voices.says(who, ms)
        near = [moves[k] for k in range(cell - _AROUND_CELLS + 1, cell + _AROUND_CELLS + 1)
                if k in moves]
        if says or len(near) < 2:
            return False
        if _PARTED <= opening[cell] < _OPEN and not voices.others(who, ms):
            return False
        if fmean(near) <= (_STILL if says is False else _VERY_STILL):
            return True
        lowest = min(opening[k] for k in range(cell - _AROUND_CELLS, cell + _AROUND_CELLS + 1)
                     if k in opening)
        return lowest >= _OPEN and fmean(near) <= _LAUGHS

    runs: list[list[int]] = []
    for cell in numbers:
        if not still(cell):
            continue
        if runs and cell - runs[-1][1] <= _GAP_CELLS and all(
            k not in opening for k in range(runs[-1][1] + 1, cell)
        ):
            runs[-1][1] = cell
        else:
            runs.append([cell, cell])
    out = []
    for first, last in runs:
        while last > first and moves.get(last, 0.0) > _OPENS:
            last -= 1
        start = view.start + (first * _CELL_MS + _EDGE_MS if first else _CUT_MS)
        end = min(view.start + (last + 1) * _CELL_MS - _EDGE_MS, view.end - _CUT_MS)
        if end - start >= _LEAST_QUIET_MS:
            out.append((start, end))
    return out


# --- everybody ------------------------------------------------------------------


@dataclass
class _Seen:
    """Somebody in one shot."""

    index: int  # of the shot
    view: View
    sitter: Sitter
    heads: list[Head]
    looks: list[Look]
    shut: list[Span]  # closed eyes, in ms
    alone: bool

    # A camera that never cuts makes one shot of three hours: these are asked thousands of times.
    def __post_init__(self) -> None:
        self._head_times = [head.ms for head in self.heads]
        self._look_times = [seen.ms for seen in self.looks]
        self._shut_from = [start for start, _ in self.shut]

    def inside(self, start: float, end: float) -> list[Look]:
        return self.looks[bisect_left(self._look_times, start):bisect_right(self._look_times, end)]

    def heads_in(self, start: float, end: float) -> list[Head]:
        return self.heads[bisect_left(self._head_times, start):bisect_right(self._head_times, end)]

    def shuts(self, ms: float) -> bool:
        after = bisect_right(self._shut_from, ms + 40)
        return after > 0 and ms <= self.shut[after - 1][1] + 40


class _People:
    def __init__(
        self, reading: Reading, names: Sequence[str], writing: Mapping[int, Sequence[Writing]],
        scenes: Sequence[int],
    ) -> None:
        self.reading, self.names, self.writing, self.scenes = reading, names, writing, scenes
        self.picture = Picture(reading.aspect, reading.height)
        self.voices = _Voices(reading)
        self.seen: dict[int, list[_Seen]] = defaultdict(list)
        company: dict[int, set[int]] = defaultdict(set)
        for seat in reading.seats:
            if seat.sitters:
                company[seat.camera].add(seat.person)
        for index, view in enumerate(reading.views):
            for sitter in view.sitters:
                if view.camera < 0 or sitter.seat < 0 or len(sitter.faces) < LEAST_FACES:
                    continue
                looks = [] if sitter.height * reading.pixels < _LEAST_TALL else [
                    seen for ms, face in sitter.faces
                    if (seen := look(ms, face, reading.aspect)) is not None]
                self.seen[reading.person(sitter)].append(_Seen(
                    index, view, sitter, heads_of(sitter, reading.seats[sitter.seat]), looks,
                    [(a * 1000, b * 1000) for a, b in closed_eyes(
                        sitter.faces, reading.aspect, reading.pixels)],
                    len(view.sitters) == 1 and len(company[view.camera]) == 1))
        self.usual: dict[tuple[int, int], Usual | None] = {}
        for who, shots in self.seen.items():
            by_camera: dict[int, list[Look]] = defaultdict(list)
            for shot in shots:
                by_camera[shot.view.camera] += shot.looks
            for camera, looks in by_camera.items():
                self.usual[who, camera] = _usual_of(looks)

    # --- one stretch of somebody ---

    def entry(self, who: int, shot: _Seen, start: float, end: float, peak: float) -> dict:
        """A stretch an editor can use as it is."""
        frames = measure(shot.heads_in(start, end) or shot.heads, self.picture)
        around = shot.inside(peak - _WITHIN_MS, peak + _WITHIN_MS)
        usual = self.usual.get((who, shot.view.camera))
        out: dict[str, Any] = {
            "who": self.names[who],
            "from": round(start / 1000, 2), "to": round(end / 1000, 2),
            "peak": round(peak / 1000, 2),
            "camera": letter(shot.view.camera), "scene": self.scenes[shot.view.camera],
            "crop": frames["crops"]["close"], "eyes_y": frames["eyes_y"]["close"],
            "face_y": frames["face_y"]["close"], "zoom_max": frames["zoom_max"]["close"],
            "crops": frames["crops"],
        }
        if around:
            turned = median(seen.turned for seen in around)
            out["turned"] = round(turned, 2)
            gazes = [seen.gaze for seen in around if seen.gaze is not None]
            if gazes and abs(turned) <= FACING:
                gaze = abs(fmean(gazes))
                if gaze <= _LENS:
                    out["lens"] = True
                elif gaze >= _ASIDE:
                    out["lens"] = False
            if usual is not None:
                out["force"] = round(force(around, usual), 2)
                if said := mood(around, usual):
                    out["mood"] = said
        return out | self.written(shot, start, end)

    def written(self, shot: _Seen, start: float, end: float) -> dict[str, bool]:
        """Can letters be read in this stretch, and did the show lay some over the picture?"""
        rows = self.writing.get(shot.index)
        if rows is None:
            return {}
        laid = any(row.kind == LAID and row.start < end and row.end > start for row in rows)
        # A jumper or a poster keeps its letters for the whole shot, even when an arm hides them.
        return {"ecrit": laid or any(row.kind != LAID for row in rows), "overlay": laid}

    # --- one person ---

    def person(self, who: int, number: int) -> dict[str, Any]:
        shots = self.seen[who]
        turns = [[round(a / 1000, 2), round(b / 1000, 2)]
                 for a, b, speaker in self.reading.turns if speaker == who]
        doubts = [[round(max(a, c) / 1000, 2), round(min(b, d) / 1000, 2)]
                  for a, b, speaker in self.reading.turns if speaker == who
                  for c, d in self.reading.doubts if c < b and d > a]
        quiet = [row for shot in shots for row in self.silences(who, shot)]
        facing, expressions = self.facing(who), self.expressions(who, quiet)
        for rows, code in ((facing, "F"), (expressions, "E")):
            for rank, row in enumerate(rows, start=1):  # what an editor calls them by
                row["id"] = f"P{number}{code}{rank:02d}"
        return {
            "id": self.names[who],
            "seen": round(sum(shot.view.lasts for shot in shots) / 1000, 1),
            "speaks": round(sum(b - a for a, b in turns), 1),
            "turns": turns, "doubts": doubts,
            "shots": [
                {"from": round(shot.view.start / 1000, 2), "to": round(shot.view.end / 1000, 2),
                 "camera": letter(shot.view.camera), "scene": self.scenes[shot.view.camera],
                 "alone": shot.alone} for shot in shots],
            "facing": facing,
            "expressions": expressions,
            "together": self.together(who),
            "quiet": [self.quiet(row) for row in quiet],
            "texts": self.texts(shots),
        }

    def texts(self, shots: Sequence[_Seen]) -> list[dict[str, Any]]:
        """What is laid over the picture while they are alone in it."""
        return [
            {"text": row.text, "from": round(max(row.start, shot.view.start) / 1000, 2),
             "to": round(min(row.end, shot.view.end) / 1000, 2)}
            for shot in shots if shot.alone
            for row in self.writing.get(shot.index) or () if row.kind == LAID
        ]

    def facing(self, who: int) -> list[dict[str, Any]]:
        """The best stretches where they are alone, turned to the camera, their eyes open: the
        ones where they look at us first, the ones with words over the picture last."""
        lids = [seen.shape[3] for shot in self.seen[who] for seen in shot.looks]
        opened = median(lids) if lids else 0.0
        found = []
        for shot in self.seen[who]:
            if not shot.alone or not shot.looks:
                continue
            # From some cameras eyes look smaller, and during a whole one they may read notes.
            usual = self.usual.get((who, shot.view.camera))
            awake = _AWAKE * max(opened, usual[3][0] if usual else 0.0)
            edge = min(400.0, shot.view.lasts / 4)
            best: tuple[float, float] | None = None
            for seen in shot.looks[::max(1, len(shot.looks) // 200)]:
                if not shot.view.start + edge <= seen.ms <= shot.view.end - edge \
                        or shot.shuts(seen.ms):
                    continue
                away = _away(shot.inside(seen.ms - _WITHIN_MS, seen.ms + _WITHIN_MS), awake)
                if away is not None and (best is None or away < best[0]):
                    best = away, seen.ms
            if best is None:
                continue
            start = max(shot.view.start, best[1] - _BEFORE_MS)
            end = min(shot.view.end, best[1] + _AFTER_MS)
            found.append((
                self.written(shot, start, end).get("overlay", False),
                best[0] - 0.6 * min(0.35, shot.sitter.height), start, end, best[1], shot))
        out: list[dict[str, Any]] = []
        for *_, start, end, peak, shot in sorted(found, key=lambda row: row[:3]):
            if len(out) >= _FACING_MOST:
                break
            if any(abs(peak / 1000 - other["peak"]) < _FACING_APART for other in out):
                continue
            row = self.entry(who, shot, start, end, peak)
            front = abs(row["turned"]) <= FACING
            row["view"] = "front" if front else "three-quarter"
            row["talks"] = self.voices.share(who, start, end) >= _TALKS
            if row["talks"]:
                row.pop("mood", None)  # lips that speak say nothing of it
            else:
                warned(row)
            row["feels"] = (f"{'de face' if front else 'de trois quarts'}, "
                            f"{'parle' if row['talks'] else 'se tait'}")
            row["stop"] = 2
            out.append(row)
        return out

    def silences(self, who: int, shot: _Seen) -> list[tuple[_Seen, Span, list[tuple]]]:
        """The silences of somebody in a shot, each with its moments: when, how strong, how."""
        usual = self.usual.get((who, shot.view.camera))
        out = []
        for start, end in _silences(shot.view, shot.sitter, who, self.voices):
            for a, b in shot.shut:  # never opens on closed eyes
                if a <= start + 40 and b - start < 600:
                    start = max(start, b + 40)
            if end - start < _LEAST_QUIET_MS:
                continue
            moments = []
            ms = start + 200
            while ms <= end - 200:
                around = shot.inside(ms - _WITHIN_MS, ms + _WITHIN_MS)
                if around and not shot.shuts(ms):
                    moments.append((
                        round(force(around, usual), 2) if usual else 0.0, ms,
                        mood(around, usual)))
                ms += _CELL_MS
            kept: list[tuple] = []
            for row in sorted(moments, key=lambda row: (-row[0], row[1])):
                if all(abs(row[1] - other[1]) >= _MOMENT_APART_MS for other in kept):
                    kept.append(row)
            out.append((shot, (start, end), sorted(kept, key=lambda row: row[1])))
        return out

    def quiet(self, row: tuple[_Seen, Span, list[tuple]]) -> dict[str, Any]:
        shot, (start, end), moments = row
        who = self.reading.person(shot.sitter)
        middle = moments[0][1] if moments else (start + end) / 2
        out = self.entry(who, shot, start, end, middle)
        for key in ("who", "peak", "force", "mood", "crops"):
            out.pop(key, None)
        out["alone"] = shot.alone
        out["listens"] = self.voices.share(None, start, end) >= _LISTENS
        out["moments"] = [
            {"at": round(ms / 1000, 2), "force": strong, **({"mood": said} if said else {})}
            for strong, ms, said in moments]
        return out

    def beside(self, shot: _Seen, crop: Sequence[float]) -> bool:
        """Is somebody else in this frame?"""
        half = self.picture.width / crop[2] / 2
        return any(
            sitter is not shot.sitter and abs(sitter.x - crop[0]) < half + sitter.width / 2
            for sitter in shot.view.sitters)

    def expressions(
        self, who: int, quiet: Sequence[tuple[_Seen, Span, list[tuple]]],
    ) -> list[dict[str, Any]]:
        """Their strongest silent faces. A small one counts less: it is blurred on a phone. The
        ones with words over the picture come last."""
        found = []
        for shot, silence, moments in quiet:
            for strong, ms, _ in moments:
                start, end = max(silence[0], ms - _BEFORE_MS), min(silence[1], ms + _AFTER_MS)
                size = min(1.0, shot.sitter.height / 0.25) ** 0.5
                if strong > 0:
                    found.append((self.written(shot, start, end).get("overlay", False),
                                  -strong * size, ms, start, end, strong, shot))
        out: list[dict[str, Any]] = []
        for _, _, ms, start, end, strong, shot in sorted(found, key=lambda row: row[:3]):
            if len(out) >= _STRONG_MOST:
                break
            if any(abs(ms / 1000 - other["peak"]) < _STRONG_APART for other in out):
                continue
            row = self.entry(who, shot, start, end, ms)
            if self.beside(shot, row["crop"]):
                continue
            row["force"] = strong
            out.append(described(row, self.voices.share(None, start, end) >= _LISTENS))
        return out

    def together(self, who: int) -> list[dict[str, Any]]:
        """The shots they share, with a frame for everybody when one holds them all."""
        out = []
        for shot in self.seen[who]:
            others = [other for person, shots in self.seen.items() if person != who
                      for other in shots if other.index == shot.index]
            if not others:
                continue
            everybody = [shot, *others]
            whole = together([Extent.of(seen.heads) for seen in everybody], self.picture)
            still = [(shot.view.start, shot.view.end)]
            for seen in everybody:
                person = self.reading.person(seen.sitter)
                own = [span for _, span, _ in self.silences(person, seen)]
                still = [(max(a, c), min(b, d)) for a, b in still for c, d in own
                         if min(b, d) - max(a, c) >= _LEAST_QUIET_MS]
            out.append({
                "from": round(shot.view.start / 1000, 2), "to": round(shot.view.end / 1000, 2),
                "camera": letter(shot.view.camera), "scene": self.scenes[shot.view.camera],
                "with": [self.names[self.reading.person(seen.sitter)] for seen in others],
                "crop": list(whole) if whole else None,
                "crops": {self.names[self.reading.person(seen.sitter)]: measure(
                    seen.heads, self.picture)["crops"]["medium"] for seen in everybody},
                "still": [[round(a / 1000, 2), round(b / 1000, 2)] for a, b in still],
                **self.written(shot, shot.view.start, shot.view.end),
            })
        return out


def warned(row: dict[str, Any]) -> dict[str, Any]:
    """The same stretch with the words it must never be put on."""
    if (said := row.get("mood", "")) != "sans sourire":
        row["never_on"] = SMILE_NEVER if said else UNSURE_NEVER
    return row


def described(row: dict[str, Any], listens: bool) -> dict[str, Any]:
    """The same stretch with the words an editor reads beside it."""
    said = row.get("mood", "")
    strong = "expression forte, à vérifier" if row["force"] >= _STRONG else ""
    row["feels"] = ", ".join(filter(None, ("écoute" if listens else "se tait", said or strong)))
    # The eye agrees with this measure too little for it to give the best mark.
    row["stop"] = 4 if row["force"] >= 2.6 else 3 if row["force"] >= _STRONG else 2
    row["talks"] = False
    return warned(row)


def who_matters(reading: Reading) -> list[int]:
    """Those who are seen or heard long enough to be somebody of the episode. The others are
    archive pictures, photographs and passers-by: nothing says who they are, and they may well be
    one of the people of the episode in other clothes."""
    seen: dict[int, float] = defaultdict(float)
    for view in reading.views:
        for sitter in view.sitters:
            if view.camera >= 0 and sitter.seat >= 0 and len(sitter.faces) >= LEAST_FACES:
                seen[reading.person(sitter)] += view.lasts / 1000
    heard: dict[int, float] = defaultdict(float)
    for start, end, who in reading.turns:
        heard[who] += (end - start) / 1000
    most = max(seen.values(), default=0.0)
    return [who for who in range(reading.people)
            if seen[who] >= max(_SEEN, _SEEN_SHARE * most) or heard[who] >= _HEARD]


def persons_of(
    reading: Reading, names: Sequence[str], writing: Mapping[int, Sequence[Writing]],
    scenes: Sequence[int],
) -> list[dict[str, Any]]:
    """Everybody who matters in the source, the one who speaks the most first.

    Each: ``id``; ``seen`` and ``speaks`` in seconds; ``turns`` and ``doubts``; ``shots``;
    ``facing``, ``expressions`` and ``together``, ready to be cut, the best ones first;
    ``quiet``, all their silences; ``texts``, what is written over them. Times are in seconds of
    the source."""
    people = _People(reading, names, writing, scenes)
    return [people.person(who, number)
            for number, who in enumerate(who_matters(reading), start=1)]

