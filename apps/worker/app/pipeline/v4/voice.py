"""The voice track: which words are heard, in which order, and where it goes silent.

It is laid first and alone. Pictures, texts and sounds are then placed on the clip as it is heard,
never the other way round: that is what frees the picture from the mouth that speaks.

A piece is a run of words of the episode. Code cuts it on the silences measured in the sound, takes
the dead air out of it, and keeps a silence only where the editor asked for one.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from .material import Material, Spans

KEPT_PAUSE = 0.16  # what is left of a pause that was cut
CUT_PAUSE = 0.30  # a longer pause is cut
KEPT_WHEN_BREATHING = 1.2
MAX_WAIT = 2.0
_WHOLE = re.compile(r"[0-9]{1,6}")
_POSITION = re.compile(
    r"(?P<silence>[Ss])?(?P<n>[0-9]{1,6})"
    r"(?:\s*(?P<sign>[+-])\s*(?P<shift>[0-9]{1,3}(?:[.,][0-9]{1,3})?))?"
)


@dataclass(frozen=True)
class Piece:
    first: int  # words of the episode, inclusive
    last: int
    wait: float = 0.0  # silence after it, in seconds
    breathe: bool = False  # keep its own pauses


@dataclass(frozen=True)
class Run:
    """A stretch of the source heard without a cut."""

    at: float  # on the clip
    start: float  # in the source
    end: float
    piece: int

    @property
    def until(self) -> float:
        return self.at + self.end - self.start


@dataclass(frozen=True)
class Spoken:
    n: int  # its number on the clip, from 1
    word: int  # its number in the episode
    text: str
    at: float
    until: float
    piece: int


@dataclass(frozen=True)
class Silence:
    n: int
    at: float
    until: float
    real: float  # seconds of it that the camera really filmed; the rest is a held picture


@dataclass
class Voice:
    pieces: list[Piece]
    runs: list[Run]
    spoken: list[Spoken]
    silences: list[Silence]
    duration: float

    def source_time(self, t: float) -> float:
        """What the camera was filming at a time of the clip."""
        run = self.runs[0]
        for candidate in self.runs:
            if candidate.at <= t + 1e-6:
                run = candidate
        return run.start + t - run.at

    def position(self, value: Any) -> float | None:
        """The time of a word ("12") or of a silence ("S1") of the clip, with a shift ("S1+0.8")."""
        match = _POSITION.fullmatch(str(value).strip())
        if not match:
            return None
        shift = float((match["shift"] or "0").replace(",", "."))
        n = int(match["n"])
        if match["silence"]:
            at = next((s.at for s in self.silences if s.n == n), None)
        else:
            at = self.spoken[n - 1].at if 1 <= n <= len(self.spoken) else None
        if at is None:
            return None
        return min(max(0.0, at - shift if match["sign"] == "-" else at + shift), self.duration)


def lay(m: Material, pieces: Sequence[Piece]) -> Voice:
    runs: list[Run] = []
    spoken: list[Spoken] = []
    silences: list[Silence] = []
    words, gaps, t = m.transcript.words, m.gaps, 0.0
    for k, piece in enumerate(pieces):
        limit = KEPT_WHEN_BREATHING if piece.breathe else CUT_PAUSE
        kept = KEPT_WHEN_BREATHING if piece.breathe else KEPT_PAUSE
        start, first = gaps.begin(piece.first), piece.first
        for i in range(piece.first, piece.last + 1):
            a, b = gaps.after(i)
            last = i == piece.last
            if not last and b - a <= limit:
                continue
            end = gaps.finish(i, stay=piece.wait) if last else a + kept / 2
            if end <= start:
                end = max(words[i].end, start + 0.05)
            at = t
            for j in range(first, i + 1):
                # a pause glued to a word is not that word: it is heard after it
                w_in = max(words[j].start, gaps.after(j - 1)[1] if j else 0.0, start)
                w_out = (
                    min(words[j].end, end)
                    if gaps.seconds(j) < 0.1
                    else min(max(gaps.after(j)[0], w_in + 0.05), end)
                )
                w_in = min(w_in, max(start, end - 0.05))
                spoken.append(
                    Spoken(
                        n=len(spoken) + 1,
                        word=j,
                        text=m.word(j),
                        at=at + w_in - start,
                        until=at + max(w_out, w_in + 0.05) - start,
                        piece=k,
                    )
                )
            runs.append(Run(at=at, start=start, end=end, piece=k))
            t = at + end - start
            if last:
                if piece.wait > 0:
                    heard_until = spoken[-1].until
                    left = max(0.0, piece.wait - (t - heard_until))
                    silences.append(
                        Silence(
                            n=len(silences) + 1,
                            at=heard_until,
                            until=t + left,
                            real=t - heard_until,
                        )
                    )
                    t += left
            else:
                start, first = max(a + kept / 2, b - kept / 2), i + 1
    return Voice(list(pieces), runs, spoken, silences, t)


def heard(voice: Voice, spelling: Mapping[int, str] | None = None) -> str:
    """The clip as somebody reads it aloud, for a judge who must not see the intentions."""
    out, piece = [], 0
    silences = {s.at: s for s in voice.silences}
    for word in voice.spoken:
        if word.piece != piece:
            out.append("|")
            piece = word.piece
        out.append((spelling or {}).get(word.word, word.text))
        silence = silences.get(word.until)
        if silence:
            out.append(f"({silence.until - silence.at:.1f} s de silence)".replace(".", ","))
    return " ".join(out)


def whole(value: Any) -> int | None:
    """A whole number as a model writes it, in figures or between quotes. Nothing else is one: not
    "²", not a truth value, not five thousand digits."""
    if type(value) is int:
        return value
    return int(value) if isinstance(value, str) and _WHOLE.fullmatch(value) else None


def seconds(value: Any, least: float, most: float) -> float | None:
    """Seconds as a model writes them, kept between two bounds; None for what is not a number."""
    if type(value) not in (int, float) or value != value:  # NaN is the one number unlike itself
        return None
    return float(max(least, min(most, value)))


def pieces_from(raw: Any, spans: Spans) -> list[Piece]:
    """The model's pieces: whole numbers inside one of the passages it was given. Anything else is
    left out, so the caller sees a voice that is shorter than promised, never an invented word."""
    pieces = []
    for item in raw if isinstance(raw, list) else []:
        if isinstance(item, list) and len(item) >= 2:
            item = {"from": item[0], "to": item[1], "wait": item[2] if len(item) > 2 else 0}
        if not isinstance(item, dict):
            continue
        first, last = item.get("from"), item.get("to")
        if (
            type(first) is not int
            or type(last) is not int
            or not any(a <= first <= last <= b for a, b in spans)
        ):
            continue
        wait = seconds(item.get("wait"), 0.0, MAX_WAIT) or 0.0
        pieces.append(Piece(first, last, wait=wait, breathe=item.get("breathe") is True))
    merged: list[Piece] = []
    for piece in pieces:
        before = merged[-1] if merged else None
        if (
            before
            and piece.first == before.last + 1
            and not before.wait
            and (before.breathe == piece.breathe)
        ):
            merged[-1] = Piece(before.first, piece.last, piece.wait, piece.breathe)
        else:
            merged.append(piece)
    return merged
