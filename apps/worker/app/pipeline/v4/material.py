"""What the editor knows of the episode: its words, its cameras, its faces and its sounds.

A model does not see a video. These lines are its eyes and its ears: who is on screen and how close,
who speaks, where it goes silent, where somebody laughs. Everything here is measured by other
modules; this one only lays it out for reading.
"""

from __future__ import annotations

import math
import re
from bisect import bisect_left, bisect_right
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from itertools import groupby
from operator import attrgetter
from typing import Any, NamedTuple

from ...models import AudienceHeatmap, Transcript
from ..clauses import Clause
from ..moment_scout import (
    MOST_REPLAYED_PERCENTILE,
    REPLAYED_PERCENTILE,
    replay_percentile,
)
from ..phrases import normalize_token
from .loudness import Gaps

SIZES = ("wide", "medium", "close")
UNKNOWN_SOUND = 0.35  # seconds of voice that no word explains: worth a line
STRONG_SOUND = 4  # from 1 to 5: a place where something breaks, shouts or goes silent
SHARPEST = 2.2  # a frame closer than this is blurred on a phone, unless the map asked for it
FRAME = 81 / 256  # width of a 9:16 frame in a 16:9 picture, at zoom 1
HEAD = 0.7  # of the width of the tightest frame of a face: the head and its hair
GLIMPSE = 0.1  # seconds: a place taken for less than this does not decide of a frame
SAME_MOMENT = 30.0  # seconds: how long a voice may go on over inserted pictures
Spans = tuple[tuple[int, int], ...]  # the runs of words a clip may use, inclusive
NOBODY = ("", "?", "les deux")  # who speaks, when the map does not hear one known person
_ENDS = ".?!…"


Times = tuple[tuple[float, float], ...]  # stretches of the source, in seconds


def _times(raw: Any) -> Times:
    return tuple((float(x[0]), float(x[1])) for x in raw or ())


def _meets(times: Times, start: float, end: float) -> bool:
    return any(a < end and b > start for a, b in times)


class Crop(NamedTuple):
    """A 9:16 frame of the picture."""

    x: float  # its centre, in shares of the picture
    y: float
    zoom: float
    most: float = SHARPEST  # how close it may come and stay sharp, without cutting the face
    least: float = 1.0  # how far it may step back. Under 1, the picture does not fill the screen


class Seen(NamedTuple):
    """A face, whoever it is, at an instant of the source: where, in shares of the picture."""

    at: float
    left: float
    right: float
    crown: float  # the top of the hair
    brows: float  # of the eyebrows
    mouth: float  # its bottom
    chin: float


class Row(NamedTuple):
    """Something written in a picture: when, where in shares of the picture, how long."""

    start: float
    end: float
    left: float
    top: float
    right: float
    bottom: float
    letters: int


def frame(crop: Sequence[float], limit: float | None = None) -> Crop:
    """A frame of the shot map. `limit`: the zoom at which it begins to cut the hair, the chin or
    the ear, when somebody measured it."""
    x, y, zoom = crop
    sharp = max(zoom, SHARPEST)
    return Crop(x, y, zoom, most=min(limit, sharp) if limit else sharp)


@dataclass(frozen=True)
class Part:
    """A stretch of a shot where somebody sits elsewhere in the picture."""

    start: float
    end: float
    crops: dict[str, dict[str, Crop]]
    titled: dict[str, Crop]


def held(crops: Sequence[dict[str, Crop]], frames: Sequence[Crop]) -> Crop | None:
    """One frame that keeps a head whole in every place it takes. `crops`: the sizes the map has
    for each place; `frames`: the one wanted there. None when the head goes too far for one."""
    if len(frames) == 1:
        return frames[0]

    def half(c: Crop) -> float:
        """Half of what a head takes in width: as it was measured, or the usual share of a frame."""
        return max(1 / c.most, HEAD / c.zoom) * FRAME / 2

    tight = [max(sizes.values(), key=lambda c: c.zoom) for sizes in crops]
    left = min(c.x - half(c) for c in tight)
    right = max(c.x + half(c) for c in tight)
    most = min(FRAME / (right - left), *(c.most for c in frames))
    if most < 1:
        return None
    zoom = min(most, *(c.zoom for c in frames))
    y = sum(c.y for c in frames) / len(frames)
    return Crop((left + right) / 2, min(max(y, 0.5 / zoom), 1 - 0.5 / zoom), zoom, most)


@dataclass(frozen=True)
class Shot:
    start: float
    end: float
    camera: str
    speaks: str
    note: str
    crops: dict[str, dict[str, Crop]]  # who -> size -> crop
    titled: dict[str, Crop] = field(default_factory=dict)  # who -> the frame with room for a title
    parts: tuple[Part, ...] = ()
    smiles: dict[str, Times] = field(default_factory=dict)
    writing: bool | None = None  # letters can be read in it (a jumper, a poster); None: unknown
    titles: Times = ()  # while the show has its own text on the picture
    rows: tuple[Row, ...] = ()  # what is written in a picture of nobody
    away: dict[str, dict[str, Times]] = field(default_factory=dict)  # who -> size -> out of frame
    scene: int | None = None  # one for all the cameras of a place at a moment; None: unknown
    listeners: frozenset[str] | None = None  # who can be shown listening in it; None: unknown

    def places(self, start: float, end: float) -> list[Shot | Part]:
        """Where people sit during a stretch of the shot, in order."""

        def seen(part: Part) -> float:
            return min(part.end, end) - max(part.start, start)

        found = [part for part in self.parts if seen(part) > GLIMPSE]
        return found or [max(self.parts, default=self, key=seen)]

    def written(self, start: float, end: float) -> list[Row]:
        """What can be read in it meanwhile, when no face decides of its frame."""
        return [row for row in self.rows if row.start < end and row.end > start]

    def smiling(self, who: str, start: float, end: float) -> bool:
        return _meets(self.smiles.get(who, ()), start, end)

    def leaves(self, who: str, size: str, start: float, end: float) -> bool:
        """A side of the face goes out of this frame in the meantime."""
        return _meets(self.away.get(who, {}).get(size, ()), start, end)


@dataclass(frozen=True)
class Face:
    """A silent face or a strong picture that can be shown under somebody else's voice."""

    id: str
    who: str
    start: float
    end: float
    what: str
    crop: Crop
    never: str = ""  # where showing it would lie or hurt
    stop: int = 0  # from 1 to 5: how well it stops a thumb
    eyes: float | None = None  # height of the eyes in the 9:16 frame, in shares, for this crop
    talks: bool = False  # the mouth moves: only good for a very short shot
    peak: float | None = None  # the exact frame to open on, or to freeze
    writing: bool | None = None  # letters can be read in it; None: nobody looked
    scene: int | None = None  # where it was filmed, as for a shot


@dataclass(frozen=True)
class Heard:
    """Something heard that is not a word."""

    start: float
    end: float
    what: str
    force: int = 0
    silent: bool = False  # a silence: already written with its length where words are numbered

    def __str__(self) -> str:
        return "{" + self.what + ("‼" if self.force >= STRONG_SOUND else "") + "}"


@dataclass
class Material:
    transcript: Transcript
    units: list[Clause]
    marks: dict[int, str]
    gaps: Gaps
    heatmap: AudienceHeatmap | None = None
    shots: list[Shot] = field(default_factory=list)
    faces: list[Face] = field(default_factory=list)
    sounds: list[Heard] = field(default_factory=list)
    cameras: dict[str, str] = field(default_factory=dict)  # what each one shows
    turns: list[tuple[float, float, str]] = field(default_factory=list)  # who speaks, and when
    seen: list[Seen] = field(default_factory=list)  # every face, several times a second

    def __post_init__(self) -> None:
        self._starts = [shot.start for shot in self.shots]
        self._heard = [sound.start for sound in self.sounds]
        self._turns = [turn[0] for turn in self.turns]
        self._names = _names(self)
        self._seen = {(who, s.scene) for s in self.shots if s.scene is not None for who in s.crops}

    # --- pictures

    @property
    def mirrors(self) -> bool:
        """Somebody looked, and found pictures without a word in them: they may be turned round."""
        return any(x.writing is False for x in (*self.shots, *self.faces))

    def shot_at(self, t: float) -> Shot | None:
        i = bisect_right(self._starts, t + 1e-6) - 1
        return self.shots[i] if i >= 0 else None

    def scenes(self, spans: Spans) -> set[int] | None:
        """Where the people heard in these passages are while they speak: somebody filmed there
        hears them, and nobody else does. None when nobody can tell."""
        words = self.transcript.words
        voices = {
            (who, shot.start): (who, shot, word.start)
            for a, b in spans
            for word in words[a : b + 1]
            if (who := self.speaker(word.start, word.end)) not in NOBODY
            and (shot := self.shot_at(word.start + 0.05))
            and shot.scene is not None
        }
        places = {self._scene_of(who, shot, t) for who, shot, t in voices.values()}
        return places - {None} if voices else None

    def _scene_of(self, who: str, shot: Shot, t: float) -> int | None:
        """The scene of somebody who is heard at `t`. The picture may be of something else for a
        while, laid over their voice: it is then the nearest one where they are seen."""
        if (who, shot.scene) in self._seen:
            return shot.scene
        seen = [s for s in self.shots if s.scene is not None and who in s.crops]
        gap, scene = min(
            ((max(s.start - t, t - s.end), s.scene) for s in seen), default=(math.inf, None)
        )
        return scene if gap <= SAME_MOMENT else None

    def camera_cuts(self, start: float, end: float) -> list[float]:
        return [s for s in self._starts if start + 1e-6 < s < end - 1e-6]

    def seen_between(self, start: float, end: float) -> list[list[Seen]]:
        """The faces of a stretch of the source, instant by instant, its end left out."""
        first, last = (bisect_left(self.seen, at, key=attrgetter("at")) for at in (start, end))
        return [[*faces] for _, faces in groupby(self.seen[first:last], attrgetter("at"))]

    def face(self, name: str) -> Face | None:
        return next((face for face in self.faces if face.id == name), None)

    # --- sounds

    def heard_between(self, start: float, end: float) -> list[Heard]:
        first = max(0, bisect_right(self._heard, start) - 3)
        out = []
        for sound in self.sounds[first:]:
            if sound.start >= end:
                break
            if sound.start >= start:
                out.append(sound)
        return out

    def speaker(self, start: float, end: float) -> str:
        i = bisect_right(self._turns, (start + end) / 2) - 1
        if i >= 0 and self.turns[i][1] >= start:
            return self.turns[i][2]
        shot = self.shot_at((start + end) / 2)
        return shot.speaks if shot and shot.speaks not in ("", "?") else ""

    # --- reading

    def word(self, i: int) -> str:
        text, mark = self.transcript.words[i].word.strip(), self.marks.get(i, "")
        return text if not mark or text.endswith(mark) else text + mark

    def said(self, span: tuple[int, int]) -> str:
        return " ".join(self.word(i) for i in range(span[0], span[1] + 1))

    def uncapped(self, i: int) -> str:
        """The word without the capital its place in the sentence gave it. A name keeps its own."""
        parts = re.split(r"(?<=['\u2019])", self.transcript.words[i].word.strip())
        return "".join(p if _shouted(p) or _key(p) in self._names else p.lower() for p in parts)


def named(m: Material, names: Mapping[str, str]) -> Material:
    """The same episode with people called by their names. `names`: the label of the map -> a name.
    A model that reads "person 2 smiles" does not know that everybody recognises that smile."""
    names = {label: name for label, name in names.items() if label and name}
    if not names:
        return m

    def of(who: str) -> str:
        return names.get(who, who)

    def keys(by_person: Mapping[str, Any]) -> dict[str, Any]:
        return {of(who): value for who, value in by_person.items()}

    # a whole label: "person 1" is also the beginning of "person 12"
    text = re.compile(rf"(?<!\w)(?:{'|'.join(map(re.escape, names))})(?!\w)")

    def written(line: str) -> str:
        return text.sub(lambda found: names[found[0]], line)

    return replace(
        m,
        shots=[
            replace(
                shot,
                speaks=of(shot.speaks),
                note=written(shot.note),
                crops=keys(shot.crops),
                titled=keys(shot.titled),
                parts=tuple(
                    replace(part, crops=keys(part.crops), titled=keys(part.titled))
                    for part in shot.parts
                ),
                smiles=keys(shot.smiles),
                away=keys(shot.away),
                listeners=shot.listeners and frozenset(map(of, shot.listeners)),
            )
            for shot in m.shots
        ],
        faces=[
            replace(face, who=of(face.who), what=written(face.what), never=written(face.never))
            for face in m.faces
        ],
        sounds=[replace(sound, what=written(sound.what)) for sound in m.sounds],
        cameras={camera: written(what) for camera, what in m.cameras.items()},
        turns=[(start, end, of(who)) for start, end, who in m.turns],
    )


def _key(part: str) -> str:
    return normalize_token(part)


def _shouted(part: str) -> bool:
    """SDF, M6, IBM: letters that are read one by one."""
    letters = [c for c in part if c.isalpha()]
    return len(normalize_token(part)) > 1 and bool(letters) and all(c.isupper() for c in letters)


def _names(m: Material) -> frozenset[str]:
    """The words of the episode that are written with a capital wherever they stand: seen with one
    where no sentence begins, and never without."""
    capital, small = set(), set()
    for i, word in enumerate(m.transcript.words):
        begins = i == 0 or m.word(i - 1)[-1:] in _ENDS
        parts = re.split(r"(?<=['\u2019])", word.word.strip())
        for n, part in enumerate(parts):
            letter = next((c for c in part if c.isalpha()), "")
            if letter.isupper() and (n > 0 or not begins):
                capital.add(_key(part))
            elif letter.islower():
                small.add(_key(part))
    return frozenset(capital - small)


def clock(t: float) -> str:
    return f"{int(t) // 60}:{int(t) % 60:02d}"


def episode_text(m: Material, *, until: float = math.inf) -> str:
    """The whole episode for the scout, or its start: one clause per line, the speaker when it
    changes, what is heard besides the words, and the passages the audience replays."""
    lines, speaking = [], ""
    for unit in m.units:
        if unit.start >= until:
            break
        who = m.speaker(unit.start, unit.end)
        if who and who != speaking:
            lines.append(f"— {who} —")
            speaking = who
        mark = ""
        percentile = replay_percentile(m.units, unit.index, unit.index, m.heatmap)
        if percentile is not None and percentile >= REPLAYED_PERCENTILE:
            mark = " ▲▲" if percentile >= MOST_REPLAYED_PERCENTILE else " ▲"
        extra = "".join(f" {s}" for s in m.heard_between(unit.start, unit.end + 0.5))
        lines.append(f"{unit.label} [{clock(unit.start)}]{mark} {unit.text}{extra}")
    return "\n".join(lines)


def span_words(m: Material, first: int, last: int, *, context: float, most: int) -> tuple[int, int]:
    """The words around some clauses, in whole clauses."""
    units = m.units
    while True:
        a, b = first, last
        start, end = units[first].start - context, units[last].end + context
        while a > 0 and units[a - 1].start >= start:
            a -= 1
        while b + 1 < len(units) and units[b + 1].end <= end:
            b += 1
        span = units[a].from_word, units[b].to_word
        if span[1] - span[0] < most or context <= 0:
            return span
        context -= 10


def join_spans(spans: Sequence[tuple[int, int]]) -> Spans:
    """The same words once: overlapping or touching passages become one. The first stays first."""
    out: list[tuple[int, int]] = []
    for a, b in spans:
        for k, (c, d) in enumerate(out):
            if a <= d + 1 and c <= b + 1:
                out[k] = (min(a, c), max(b, d))
                break
        else:
            out.append((a, b))
    return tuple(out) if len(out) == len(spans) else join_spans(out)


def extract_text(m: Material, spans: Spans, *, doubtful: Sequence[int] = ()) -> str:
    """The passages word by word, the main one first."""
    blocks = [_extract(m, spans[0], doubtful)]
    for span in spans[1:]:
        at = clock(m.transcript.words[span[0]].start)
        blocks.append(f"=== AILLEURS DANS L'ÉPISODE, À {at} ===\n{_extract(m, span, doubtful)}")
    return "\n\n".join(blocks)


def _extract(m: Material, span: tuple[int, int], doubtful: Sequence[int]) -> str:
    """Every word with its number, the silences with their length, the camera when it changes, and
    the sounds. ``(?)`` follows a word the transcription is unsure of."""
    lines, camera, speaking = [], None, ""
    unsure = set(doubtful)
    for unit in m.units:
        if unit.to_word < span[0] or unit.from_word > span[1]:
            continue
        who = m.speaker(unit.start, unit.end)
        if who and who != speaking:
            lines.append(f"— {who} —")
            speaking = who
        tokens = []
        for i in range(unit.from_word, unit.to_word + 1):
            shot = m.shot_at(m.transcript.words[i].start + 0.05)
            if shot and shot is not camera:
                camera = shot
                what = m.cameras.get(shot.camera, shot.camera)
                tokens.append(f"[image : {what}{', ' + shot.note if shot.note else ''}]")
            tokens.append(f"{i}·{m.word(i)}{'(?)' if i in unsure else ''}")
            pause, noise = m.gaps.seconds(i), m.gaps.noise(i)
            a, b = m.gaps.after(i)
            heard = m.heard_between(m.transcript.words[i].start, max(b, a + 0.01))
            tokens += [str(sound) for sound in heard if not sound.silent]
            if noise >= UNKNOWN_SOUND and not heard:
                tokens.append(f"{{on entend quelque chose, {noise:.1f} s}}".replace(".", ","))
            if pause - noise >= 0.6:
                tokens.append(f"(silence {pause - noise:.1f} s)".replace(".", ","))
            elif pause >= 0.18:
                tokens.append("/")
        lines.append(f"[{clock(unit.start)}] " + " ".join(tokens))
    return "\n".join(lines)


def shot_from(raw: dict[str, Any], cameras: dict[str, Any]) -> Shot:
    """A line of the shot map. Crops are per person; one set alone is the camera's own person."""
    camera = cameras.get(raw.get("camera"), {})
    owner = str(camera.get("who") or "?")

    def by_person(value: Any, keys: Sequence[str]) -> dict[str, Any]:
        value = value or {}
        return {owner: value} if any(key in value for key in keys) else value

    def crops_of(place: dict[str, Any]) -> dict[str, dict[str, Crop]]:
        most = by_person(place.get("zoom_max"), SIZES)
        return {
            who: {
                size: frame(crop, most.get(who, {}).get(size))
                for size, crop in own.items()
                if size in SIZES
            }
            for who, own in by_person(place.get("crops"), SIZES).items()
            if isinstance(own, dict)
        }

    def titled_of(place: dict[str, Any]) -> dict[str, Crop]:
        return {
            who: frame(own["crop"], own.get("zoom_max"))
            for who, own in by_person(place.get("titled"), ("crop",)).items()
            if own.get("crop")
        }

    smiles = raw.get("smiles") or {}
    if isinstance(smiles, list):
        smiles = {owner: smiles}
    texts = raw.get("ecritures") or ()
    shown = [text for text in texts if text.get("genre") == "incrusté"]
    faces = raw.get("crops") or "eyes_y" in camera
    return Shot(
        start=float(raw["from"]),
        end=float(raw["to"]),
        camera=str(raw.get("camera") or "?"),
        speaks=str(raw.get("speaks") or "?"),
        note=str(raw.get("note") or "").strip()[:80],
        crops=crops_of(raw if raw.get("crops") else camera),
        titled=titled_of(raw),
        parts=tuple(
            Part(float(p["from"]), float(p["to"]), crops_of(p), titled_of(p))
            for p in raw.get("parts") or []
        ),
        smiles={who: _times(spans) for who, spans in smiles.items()},
        writing=raw.get("ecrit"),
        titles=tuple((float(text["de"]), float(text["a"])) for text in shown),
        rows=() if faces else tuple(
            Row(text["de"], text["a"], *text["ou"], letters=sum(map(str.isalnum, text["texte"])))
            for text in texts
        ),
        away={
            who: {size: _times(spans) for size, spans in own.items()}
            for who, own in by_person(raw.get("sort"), (*SIZES, "titled")).items()
        },
        scene=raw.get("scene"),
    )
