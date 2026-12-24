"""Who speaks, when several faces share the picture.

Three measures, none of them good enough alone:

- the lips, whose opening changes with every syllable: clear on a face seen from the
  front, noise on one that is small or turned to the other person;
- the pixels of the mouth, which change more than the rest of the face when it speaks,
  whatever way the head is turned;
- the voice. Nothing says whose it is, but it does not depend on the size of a face.
  The mouths of all the shots teach which voice belongs to the person on the left and
  which to the one on the right; the voice then settles the instants where no mouth can
  be read.

The answer is a few long turns, not the best guess at each instant: a crop that goes to
somebody for half a second is worse than one that stays. Times are in ms.
"""

from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from itertools import accumulate, pairwise
from statistics import fmean

_STEP_MS = 1000 / 6
# Everything measured on a mouth is averaged this far on each side: two or three words.
_AROUND_MS, _LEAST_MEASURES = 700, 3
# Lips are compared between samples at most this far apart; a larger change than this
# share of the face is a mistake of the measure.
_LIPS_GAP_MS, _LIPS_MOST = 250, 0.1
# What is measured on a mouth that says nothing: pixels of opening, levels of grey.
_LIPS_NOISE, _STIR_NOISE = 0.6, 0.3
# Somebody alone in the picture whose lips move more than this speaks.
_LIPS_SPEAKING = 0.01
# A face is often missed for a second: it left when it was not seen this far around.
_GONE_MS, _GONE = 1500, 1.0
# With nothing else to tell them apart, the largest and most central face.
_PROMINENT = 0.1
# Evidence it takes to turn to somebody else, summed over the instants.
_TURNING = 5.0
# People take turns when nobody talks: a turn moves this far to the best pause.
_PAUSE_MS = 300

# --- the voice ------------------------------------------------------------------
_VOICE_MS = 750  # heard this far around each instant
# An instant is never told by itself, or by the seconds around it: the mistakes of the
# mouths would come back as the word of the voice.
_BLOCK_MS, _LEAST_INSTANTS = 5000, 60
_RIDGE = 0.25  # per instant: a minute of speech teaches about twenty numbers
# How much the voice counts next to the mouths, once it agrees with them well enough
# (correlation). Under the first bound the voices were not told apart: somebody off
# screen, music, or a camera that goes around the people.
_VOICE_WEIGHT, _VOICE_MOST = 0.7, 1.5
_AGREES = 0.2, 0.5


@dataclass(frozen=True)
class Look:
    """A face at one instant."""

    ms: float
    lips: float | None  # opening, as a share of the height of the face
    stir: tuple[float, float] | None  # what changes at the mouth, and above it


@dataclass(frozen=True)
class Person:
    """A face followed for as long as one camera of the source shows it."""

    looks: tuple[Look, ...]
    pixels: float  # height of the face in the measured picture
    x: float  # place in the picture
    side: int  # turned to the right of the picture (1), to its left (-1), or neither
    prominence: float


@dataclass(frozen=True)
class Shot:
    """What one camera of the source shows between two cuts."""

    start: float
    end: float
    people: tuple[Person, ...]


@dataclass(frozen=True)
class Voice:
    """The sound of a stretch of the source: at each step a level, then its shape."""

    start: float
    step: float
    rows: tuple[tuple[float, ...], ...]


class Speech:
    """When somebody speaks, from the word clock."""

    def __init__(self, words: Iterable[tuple[float, float]]) -> None:
        self._words = sorted(words)
        self._starts = [start for start, _ in self._words]

    def at(self, ms: float) -> bool:
        index = bisect_right(self._starts, ms) - 1
        return index >= 0 and ms <= self._words[index][1]

    def pause(self, ms: float) -> float:
        """The end of the pause where a turn guessed at ``ms`` most likely happens."""
        pauses = [
            (self._words[index][0] - self._words[index - 1][1]
             - abs(self._words[index][0] - ms) / 4, self._words[index][0])
            for index in range(
                max(1, bisect_left(self._starts, ms - _PAUSE_MS)),
                bisect_right(self._starts, ms + _PAUSE_MS))
        ]
        return max(pauses)[1] if pauses else ms


class _Series:
    """Means of a measure over any stretch of time."""

    def __init__(self, points: Iterable[tuple[float, float]]) -> None:
        points = list(points)
        self._times = [ms for ms, _ in points]
        self._sums = [0.0, *accumulate(value for _, value in points)]

    def around(self, ms: float, reach: float, least: int = 1) -> float | None:
        first, last = bisect_left(self._times, ms - reach), bisect_right(self._times, ms + reach)
        if last - first < least:
            return None
        return (self._sums[last] - self._sums[first]) / (last - first)


# --- the mouths -----------------------------------------------------------------


class _Mouth:
    """How much the mouth of one person moves while somebody speaks."""

    def __init__(self, person: Person, speech: Speech) -> None:
        self._noise = _LIPS_NOISE / person.pixels
        self._lips = _Series(
            (middle, min(_LIPS_MOST, abs(new.lips - old.lips)))
            for old, new in pairwise(person.looks)
            if old.lips is not None and new.lips is not None
            and new.ms - old.ms <= _LIPS_GAP_MS and speech.at(middle := (old.ms + new.ms) / 2)
        )
        stirs = [(look.ms, *look.stir) for look in person.looks
                 if look.stir is not None and speech.at(look.ms)]
        self._mouth = _Series((ms, mouth) for ms, mouth, _ in stirs)
        self._above = _Series((ms, above) for ms, _, above in stirs)
        self._seen = _Series((look.ms, 1.0) for look in person.looks)

    def lips(self, ms: float) -> float | None:
        return self._lips.around(ms, _AROUND_MS, _LEAST_MEASURES)

    def is_gone(self, ms: float) -> bool:
        return self._seen.around(ms, _GONE_MS) is None

    def moves(self, ms: float) -> float | None:
        """How likely this person speaks around ``ms``: only the difference with the
        others means something. None when the mouth cannot be read."""
        if (lips := self.lips(ms)) is None:
            return None
        moves = math.log(lips + self._noise)
        mouth = self._mouth.around(ms, _AROUND_MS, _LEAST_MEASURES)
        above = self._above.around(ms, _AROUND_MS, _LEAST_MEASURES)
        if mouth is not None and above is not None:
            moves += math.log((mouth + _STIR_NOISE) / (above + _STIR_NOISE))
        return moves


def _evidence(mouths: Sequence[_Mouth], ms: float) -> list[float]:
    """What says that each person speaks, against the others; all 0 when nothing does."""
    moves = [mouth.moves(ms) for mouth in mouths]
    known = [value for value in moves if value is not None]
    if len(known) < 2:
        return [0.0] * len(mouths)
    return [0.0 if value is None else value - fmean(known) for value in moves]


def _left_first(shot: Shot) -> tuple[int, int]:
    return (0, 1) if shot.people[0].x <= shot.people[1].x else (1, 0)


def _side(shot: Shot, mouths: Sequence[_Mouth], ms: float, row: Sequence[float]) -> float | None:
    """On which side of the two people somebody speaks, from 1 (left) to -1 (right).
    None when the picture does not tell."""
    if len(shot.people) == 2 and any(row):
        left, right = _left_first(shot)
        return max(-1.0, min(1.0, row[left] - row[right]))
    if len(shot.people) == 1 and (side := shot.people[0].side):
        # Whoever films two people stays on one side of them: the one on the left looks to
        # the right in a close-up too. Lips that do not move show who listens.
        if (lips := mouths[0].lips(ms)) is not None:
            return side * max(-1.0, min(1.0, math.log((lips + 1e-6) / _LIPS_SPEAKING)))
    return None


# --- the voice ------------------------------------------------------------------


class _Sound:
    """The shape of the voice heard around an instant, words only."""

    def __init__(self, voices: Sequence[Voice], speech: Speech) -> None:
        spoken = sorted(
            (ms, row[1:]) for voice in voices for index, row in enumerate(voice.rows)
            if speech.at(ms := voice.start + (index + 0.5) * voice.step)
        )
        self._shapes = [
            _Series((ms, row[column]) for ms, row in spoken)
            for column in range(len(spoken[0][1]) if spoken else 0)
        ]

    def around(self, ms: float) -> list[float] | None:
        shape = [series.around(ms, _VOICE_MS, _LEAST_MEASURES) for series in self._shapes]
        return None if not shape or shape[0] is None else shape


class _Lesson:
    """What some instants teach about whose voice is whose (ridge regression)."""

    def __init__(self, size: int) -> None:
        self.count = 0
        self.right = [0.0] * size
        self.matrix = [[0.0] * size for _ in range(size)]

    def add(self, voice: Sequence[float], side: float) -> None:
        self.count += 1
        for index, value in enumerate(voice):
            self.right[index] += value * side
            row = self.matrix[index]
            for column, other in enumerate(voice):
                row[column] += value * other

    def combine(self, other: _Lesson, sign: int) -> _Lesson:
        both = _Lesson(len(self.right))
        both.count = self.count + sign * other.count
        both.right = [a + sign * b for a, b in zip(self.right, other.right, strict=True)]
        both.matrix = [
            [a + sign * b for a, b in zip(row, more, strict=True)]
            for row, more in zip(self.matrix, other.matrix, strict=True)
        ]
        return both

    def weights(self) -> list[float]:
        """Gauss elimination: the ridge keeps the matrix far from singular."""
        size = len(self.right)
        rows = [[*row, value] for row, value in zip(self.matrix, self.right, strict=True)]
        for index in range(size):
            rows[index][index] += _RIDGE * self.count
        for index, pivot in enumerate(rows):
            for row in rows[index + 1:]:
                factor = row[index] / pivot[index]
                for column in range(index, size + 1):
                    row[column] -= factor * pivot[column]
        found = [0.0] * size
        for index in reversed(range(size)):
            known = sum(rows[index][column] * found[column] for column in range(index + 1, size))
            found[index] = (rows[index][size] - known) / rows[index][index]
        return found


def _told(instants: Sequence[tuple[float, list[float], float | None]]) -> list[float]:
    """What the voice says of each instant ``(ms, voice, side the mouths see)``: positive
    for the left, 0 when it cannot tell."""
    silent = [0.0] * len(instants)
    taught = [voice for _, voice, side in instants if side is not None]
    if len(taught) < _LEAST_INSTANTS:
        return silent
    middle = [fmean(column) for column in zip(*taught, strict=True)]
    spread = [
        math.sqrt(fmean((value - center) ** 2 for value in column)) + 1e-6
        for column, center in zip(zip(*taught, strict=True), middle, strict=True)
    ]
    scaled = [
        [(value - center) / width
         for value, center, width in zip(voice, middle, spread, strict=True)]
        for _, voice, _ in instants
    ]
    lessons: dict[int, _Lesson] = {}
    for (ms, _, side), voice in zip(instants, scaled, strict=True):
        lesson = lessons.setdefault(int(ms // _BLOCK_MS), _Lesson(len(middle)))
        if side is not None:
            lesson.add(voice, side)
    whole = _Lesson(len(middle))
    for lesson in lessons.values():
        whole = whole.combine(lesson, 1)
    others = {block: whole.combine(lesson, -1) for block, lesson in lessons.items()}
    if min(lesson.count for lesson in others.values()) < _LEAST_INSTANTS:
        return silent
    weights = {block: lesson.weights() for block, lesson in others.items()}
    said = [
        sum(map(float.__mul__, weights[int(ms // _BLOCK_MS)], voice))
        for (ms, _, _), voice in zip(instants, scaled, strict=True)
    ]
    # Halfway between what is said while the left one speaks and while the right one does.
    pairs = [(value, side) for value, (_, _, side) in zip(said, instants, strict=True) if side]
    left, right = (
        sum(value * abs(side) for value, side in pairs if side * sign > 0)
        / (sum(abs(side) for _, side in pairs if side * sign > 0) or math.inf)
        for sign in (1, -1)
    )
    low, high = _AGREES
    trust = min(1.0, (_correlation(pairs) - low) / (high - low))
    if trust <= 0 or left <= right:
        return silent
    return [
        trust * max(-_VOICE_MOST, min(_VOICE_MOST, (2 * value - left - right) / (left - right)))
        for value in said
    ]


def _correlation(pairs: Sequence[tuple[float, float]]) -> float:
    if not pairs:
        return 0.0
    x, y = (fmean(column) for column in zip(*pairs, strict=True))
    return sum((a - x) * (b - y) for a, b in pairs) / math.sqrt(
        sum((a - x) ** 2 for a, _ in pairs) * sum((b - y) ** 2 for _, b in pairs) + 1e-12)


# --- the turns ------------------------------------------------------------------


def _path(rows: Sequence[Sequence[float]]) -> list[int]:
    """Whom to hold at each instant: the way through that gathers the most evidence, where
    turning to somebody else has a price (Viterbi)."""
    best = list(rows[0])
    origins: list[list[int]] = []
    for row in rows[1:]:
        top = max(range(len(best)), key=best.__getitem__)
        origins.append([
            who if value >= best[top] - _TURNING else top for who, value in enumerate(best)
        ])
        best = [max(value, best[top] - _TURNING) + more
                for value, more in zip(best, row, strict=True)]
    path = [max(range(len(best)), key=best.__getitem__)]
    for origin in reversed(origins):
        path.append(origin[path[-1]])
    return path[::-1]


def who_speaks(
    shots: Sequence[Shot], speech: Speech, voices: Sequence[Voice] = ()
) -> list[list[tuple[float, int]]]:
    """For each shot, whom to hold and from when on: ``(ms, index in shot.people)``."""
    sound = _Sound(voices, speech)
    looked = []
    heard: dict[tuple[int, int], tuple[float, list[float], float | None]] = {}
    for number, shot in enumerate(shots):
        steps = max(1, round((shot.end - shot.start) / _STEP_MS))
        times = [shot.start + (index + 0.5) * (shot.end - shot.start) / steps
                 for index in range(steps)]
        mouths = [_Mouth(person, speech) for person in shot.people]
        rows = [_evidence(mouths, ms) for ms in times]
        looked.append((times, mouths, rows))
        for index, (ms, row) in enumerate(zip(times, rows, strict=True)):
            side = _side(shot, mouths, ms, row)
            if (side is not None or len(mouths) == 2) and (voice := sound.around(ms)):
                heard[number, index] = ms, voice, side
    told = dict(zip(heard, _told(list(heard.values())), strict=True))
    turns: list[list[tuple[float, int]]] = []
    for number, (shot, (times, mouths, rows)) in enumerate(zip(shots, looked, strict=True)):
        if len(mouths) < 2:
            turns.append([(shot.start, 0)] if mouths else [])
            continue
        for index, (ms, row) in enumerate(zip(times, rows, strict=True)):
            for who, (person, mouth) in enumerate(zip(shot.people, mouths, strict=True)):
                row[who] += _PROMINENT * math.log(person.prominence) - _GONE * mouth.is_gone(ms)
            if len(mouths) == 2:
                left, right = _left_first(shot)
                row[left] += _VOICE_WEIGHT * told.get((number, index), 0.0)
                row[right] -= _VOICE_WEIGHT * told.get((number, index), 0.0)
        path = _path(rows)
        held = [(shot.start, path[0])]
        for (before, after), (last, first) in zip(pairwise(path), pairwise(times), strict=True):
            if before != after:
                # Two turns looking for the same pause still come one after the other.
                held.append((max(held[-1][0] + 1, speech.pause((last + first) / 2)), after))
        turns.append(held)
    return turns
