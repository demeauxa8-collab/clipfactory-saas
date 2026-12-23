"""What the editor knows of the episode: its words, its cameras, its faces and its sounds.

A model does not see a video. These lines are its eyes and its ears: who is on screen and how close,
who speaks, where it goes silent, where somebody laughs. Everything here is measured by other
modules; this one only lays it out for reading.
"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from ...models import AudienceHeatmap, Transcript
from ..clauses import Clause
from ..moment_scout import (
    MOST_REPLAYED_PERCENTILE,
    REPLAYED_PERCENTILE,
    replay_percentile,
)
from .loudness import Gaps

SIZES = ("wide", "medium", "close")
UNKNOWN_SOUND = 0.35  # seconds of voice that no word explains: worth a line
STRONG_SOUND = 4  # from 1 to 5: a place where something breaks, shouts or goes silent
Crop = tuple[float, float, float]  # centre of the 9:16 frame in shares of the picture, then zoom
Spans = tuple[tuple[int, int], ...]  # the runs of words a clip may use, inclusive


@dataclass(frozen=True)
class Part:
    """A stretch of a shot where somebody sits elsewhere in the picture."""

    start: float
    end: float
    crops: dict[str, dict[str, Crop]]
    titled: dict[str, Crop]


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
    smiles: dict[str, tuple[tuple[float, float], ...]] = field(default_factory=dict)
    writing: bool | None = None  # letters can be read in it (a jumper, a poster); None: unknown

    def between(self, start: float, end: float) -> Shot | Part:
        """The frames for a stretch of the shot: those of the part it overlaps most."""
        return max(self.parts, default=self, key=lambda p: min(p.end, end) - max(p.start, start))

    def smiling(self, who: str, start: float, end: float) -> bool:
        return any(a < end and b > start for a, b in self.smiles.get(who, ()))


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

    def __post_init__(self) -> None:
        self._starts = [shot.start for shot in self.shots]
        self._heard = [sound.start for sound in self.sounds]
        self._turns = [turn[0] for turn in self.turns]

    # --- pictures

    @property
    def mirrors(self) -> bool:
        """Somebody looked, and found pictures without a word in them: they may be turned round."""
        return any(x.writing is False for x in (*self.shots, *self.faces))

    def shot_at(self, t: float) -> Shot | None:
        i = bisect_right(self._starts, t + 1e-6) - 1
        return self.shots[i] if i >= 0 else None

    def camera_cuts(self, start: float, end: float) -> list[float]:
        return [s for s in self._starts if start + 1e-6 < s < end - 1e-6]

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


def clock(t: float) -> str:
    return f"{int(t) // 60}:{int(t) % 60:02d}"


def episode_text(m: Material) -> str:
    """The whole episode for the scout: one clause per line, the speaker when it changes, what is
    heard besides the words, and the passages the audience replays."""
    lines, speaking = [], ""
    for unit in m.units:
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

    def crops_of(sizes: Any) -> dict[str, dict[str, Crop]]:
        sizes = sizes or {}
        if any(size in sizes for size in SIZES):
            sizes = {owner: sizes}
        return {
            who: {size: tuple(crop) for size, crop in own.items() if size in SIZES}
            for who, own in sizes.items()
            if isinstance(own, dict)
        }

    def titled_of(value: Any) -> dict[str, Crop]:
        value = value or {}
        if "crop" in value:
            value = {owner: value}
        return {who: tuple(own["crop"]) for who, own in value.items() if own.get("crop")}

    smiles = raw.get("smiles") or {}
    if isinstance(smiles, list):
        smiles = {owner: smiles}
    return Shot(
        start=float(raw["from"]),
        end=float(raw["to"]),
        camera=str(raw.get("camera") or "?"),
        speaks=str(raw.get("speaks") or "?"),
        note=str(raw.get("note") or "").strip()[:80],
        crops=crops_of(raw.get("crops") or camera.get("crops")),
        titled=titled_of(raw.get("titled")),
        parts=tuple(
            Part(
                float(p["from"]),
                float(p["to"]),
                crops_of(p.get("crops")),
                titled_of(p.get("titled")),
            )
            for p in raw.get("parts") or []
        ),
        smiles={
            who: tuple((float(x[0]), float(x[1])) for x in spans) for who, spans in smiles.items()
        },
    )
