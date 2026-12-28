"""A measured source, before anybody is named: its shots, its cameras, its seats, its sound.

``read_report`` puts together what ``native/facemap`` measured. The rest answers the questions
everybody asks about somebody in a shot: where the whole head is, when the eyes are closed,
which vertical frames hold them. shot_plans.py writes the map from it, shot_people.py the
people.
"""

from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from itertools import pairwise
from statistics import median
from typing import Any

from .face_map import Face
from .shot_cameras import Seat, Sitter, View, find_cameras, find_people, find_seats, views_of
from .shot_frames import Extent, Head, Picture, closest, exits, frames, heights, titled
from .shot_voices import Heard, Mouths, Turn, told_apart
from .shot_writing import Words, words_of

Span = tuple[float, float]

BOTH, UNKNOWN = "les deux", "?"  # who is seen or heard, when it is not one known person

# A person of a camera is measured in the shot from this many pictures on.
LEAST_FACES = 3
# Somebody seen for less than this share of what the camera shows is a mistake.
_RARE = 0.05
# What the face box leaves out when the head itself was not measured, in heights and widths.
_ABOVE, _BELOW, _BESIDE = 0.55, 0.14, 0.12
# In heights of the box too: where the eyebrows and the bottom of the mouth are when nobody saw
# them, and half of an eyebrow.
_BROWS, _MOUTH, _THICK = 0.11, 0.84, 0.03
_HEAD_AROUND_MS = 3000
# Pixels of face under which the lips say little about whose voice it is.
_LEAST_LIPS = 100

# --- closed eyes ----------------------------------------------------------------
# Against the usual opening of the same eyes around that time: closed under the first share,
# open again over the second one.
_CLOSING, _OPEN_AGAIN = 0.6, 0.75
_USUAL_MS, _USUAL_SHARE, _USUAL_LEAST = 10_000, 0.7, 0.11
_LEAST_EYES = 90  # pixels of face under which eyelids are noise
_LEAST_CLOSED_MS, _EYES_GAP_MS = 80, 260


def letter(number: int) -> str:
    """A, B… without the T of the transitions, then AA, AB… as many letters as it takes."""
    letters = "ABCDEFGHIJKLMNOPQRSUVWXYZ"
    name = ""
    while number >= 0:
        name = letters[number % len(letters)] + name
        number = number // len(letters) - 1
    return name


# --- reading a report -----------------------------------------------------------


@dataclass
class Reading:
    """A measured source, before anybody is named."""

    aspect: float
    height: int
    views: list[View]
    cameras: list[list[View]]
    seats: list[Seat]
    people: int
    heard: Heard
    pixels: float
    read: list[tuple[float, list[Words]]] = field(default_factory=list)  # the writing
    turns: list[Turn] = field(default_factory=list)
    doubts: list[Span] = field(default_factory=list)  # when who speaks is not clear, in ms
    wanted: list[Span] = field(default_factory=list)  # the passages, in ms; empty for all

    @property
    def tall(self) -> float:
        return 1 / self.aspect

    def person(self, sitter: Sitter) -> int:
        return self.seats[sitter.seat].person

    def mouths(self) -> Mouths:
        """The lips of the people, by person."""
        mouths = Mouths(self.heard)
        for number, views in enumerate(self.cameras):
            for view in views:
                for sitter in view.sitters:
                    if sitter.seat >= 0 and self.person(sitter) >= 0:
                        mouths.add(self.person(sitter), sitter.faces, self.pixels, number)
        return mouths


def read_report(report: dict, *, source_height: int | None = None) -> Reading:
    """Shots, cameras and seats of a report of the tool; the people by their colours."""
    pixels = float(report["height"])
    aspect = float(report["width"]) / pixels
    views = [view for window in report["windows"] for view in views_of(window, 1 / aspect)]
    cameras = find_cameras(views)
    seats = find_seats(cameras, 1 / aspect)
    _drop_rare(seats, cameras)
    seats = find_seats(cameras, 1 / aspect)
    heard = Heard([
        (float(window["start_ms"]), window.get("voice") or []) for window in report["windows"]
    ])
    read = sorted(
        ((float(frame["ms"]), words_of(frame["text"], aspect))
         for window in report["windows"] for frame in window["frames"] if "text" in frame),
        key=lambda row: row[0])
    reading = Reading(
        aspect, source_height or int(pixels), views, cameras, seats, 0, heard, pixels, read)
    reading.people = find_people(seats, cameras, by_voice(reading))
    return reading


def _drop_rare(seats: Sequence[Seat], cameras: Sequence[Sequence[View]]) -> None:
    """Forget the hands and the paintings that were a face for a second."""
    for number, views in enumerate(cameras):
        looked = sum(len(view.samples) for view in views)
        here = [index for index, seat in enumerate(seats) if seat.camera == number]
        rare = {index for index in here if seats[index].lasts < _RARE * looked}
        if len(rare) < len(here):
            for view in views:
                view.sitters = [sitter for sitter in view.sitters if sitter.seat not in rare]


def by_voice(reading: Reading) -> Callable[[Seat, Seat], float | None]:
    """Tells two seats apart by the voice heard while their lips move."""
    taught: dict[int, list[int]] = {}

    def steps(seat: Seat) -> list[int]:
        if id(seat) not in taught:
            mouths = Mouths(reading.heard)
            for sitter in seat.sitters:
                if sitter.height * reading.pixels >= _LEAST_LIPS:
                    mouths.add(0, sitter.faces, reading.pixels)
            taught[id(seat)] = [step for step in sorted(mouths.seen)
                                if mouths.alone(step) is not None]
        return taught[id(seat)]

    return lambda one, other: told_apart(reading.heard, steps(one), steps(other))


# --- the people of a shot -------------------------------------------------------


def heads_of(sitter: Sitter, seat: Seat) -> list[Head]:
    """Where the whole head is on every picture: measured now and then, carried by the face
    box in between."""
    measured = _head_offsets(sitter.faces)
    usual = _usual(measured) or _usual(
        [row for other in seat.sitters for row in _head_offsets(other.faces)])
    times = [row[0] for row in measured]
    out = []
    for ms, face in sitter.faces:
        near = measured[bisect_left(times, ms - _HEAD_AROUND_MS):
                        bisect_right(times, ms + _HEAD_AROUND_MS)]
        above, left, right = _usual(near) or usual or (_ABOVE, _BESIDE, _BESIDE)
        out.append(Head(
            ms, min(face.x + 0.14 * face.width, face.x - left * face.width),
            max(face.x + 0.86 * face.width, face.x + (1 + right) * face.width),
            face.y - above * face.height, face.y - 0.45 * above * face.height,
            face.eye_y, _chin(face),
            (face.x + 0.14 * face.width, face.x + 0.86 * face.width),
        ))
    return _steady(out)


def _chin(face: Face) -> float:
    below = face.y + face.height
    chin = max(below, face.chin) if face.chin else below + _BELOW * face.height
    return min(chin, face.y + 1.35 * face.height)


def edges_of(face: Face) -> tuple[float, ...]:
    """Where a face is, whoever it is and whatever is around it: its left, its right, the top of
    its hair, the top of its eyebrows, the bottom of its mouth and its chin. In that order from
    the top to the bottom, also when it lies on its side or hangs upside down."""
    between = [y for _, y in face.brows] or [face.y + _BROWS * face.height]
    between += [y for _, y in face.lips] or [face.y + _MOUTH * face.height]
    brows, mouth = min(between) - _THICK * face.height, max(between)
    return (face.x, face.x + face.width, min(brows, face.y - _ABOVE * face.height),
            brows, mouth, max(mouth, _chin(face)))


def _head_offsets(faces: Sequence[tuple[float, Face]]) -> list[tuple[float, ...]]:
    """What the head adds to the box of the face: above, on its left and on its right."""
    return [
        (ms, (face.y - face.head[1]) / face.height, (face.x - face.head[0]) / face.width,
         (face.head[2] - face.x - face.width) / face.width)
        for ms, face in faces if face.head
    ]


def _usual(rows: Sequence[tuple[float, ...]]) -> tuple[float, ...] | None:
    return tuple(median(values) for values in zip(*rows, strict=True))[1:] if rows else None


def _steady(heads: list[Head], reach: float = 0.06) -> list[Head]:
    """Without the boxes that jump away for a picture or two: mistakes, not moves."""
    if len(heads) < 5:
        return heads
    kept = []
    for index, head in enumerate(heads):
        near = heads[max(0, index - 3):index + 4]
        if (
            abs(head.middle - median(h.middle for h in near)) < reach
            and abs(head.eyes - median(h.eyes for h in near)) < reach
            and abs(head.chin - head.crown - median(h.chin - h.crown for h in near)) < reach
        ):
            kept.append(head)
    return kept if len(kept) >= 3 else heads


def closed_eyes(faces: Sequence[tuple[float, Face]], aspect: float, pixels: float) -> list[Span]:
    """When the eyes of somebody are closed, in seconds."""
    rows = []
    for ms, face in faces:
        if face.lids is None or not face.eyes or face.height * pixels < _LEAST_EYES:
            continue
        (x0, y0), (x1, y1) = face.eyes
        gap = math.hypot((x1 - x0) * aspect, y1 - y0)
        if gap > 0:
            rows.append((ms, sum(face.lids) / 2 * face.height / gap))
    if len(rows) < 8:
        return []
    times = [ms for ms, _ in rows]
    opening, reference, until = [], 0.0, -math.inf
    for ms, value in rows:
        if ms > until:  # the usual opening, looked at again every second
            near = sorted(v for _, v in rows[bisect_left(times, ms - _USUAL_MS):
                                             bisect_right(times, ms + _USUAL_MS)])
            reference = max(_USUAL_LEAST, near[int((len(near) - 1) * _USUAL_SHARE)])
            until = ms + 1000
        opening.append(value / reference)
    found: list[Span] = []
    index, step = 0, _usual_step(times)
    while index < len(rows):
        if opening[index] >= _CLOSING:
            index += 1
            continue
        first = last = index
        while first > 0 and opening[first - 1] < _OPEN_AGAIN \
                and times[first] - times[first - 1] <= _EYES_GAP_MS:
            first -= 1
        while last + 1 < len(rows) and opening[last + 1] < _OPEN_AGAIN \
                and times[last + 1] - times[last] <= _EYES_GAP_MS:
            last += 1
        end = times[last] + step
        if end - times[first] >= _LEAST_CLOSED_MS:
            # The picture before the first closed one already shows them closing.
            start = max(times[0], times[first] - min(80.0, step))
            if found and start / 1000 <= found[-1][1]:
                found[-1] = (found[-1][0], round(end / 1000, 2))
            else:
                found.append((round(start / 1000, 2), round(end / 1000, 2)))
        index = last + 1
    return found


def _usual_step(times: Sequence[float]) -> float:
    return min(200.0, median(b - a for a, b in pairwise(times)))


# --- the frames of somebody ----------------------------------------------------


def measure(heads: Sequence[Head], picture: Picture) -> dict[str, Any]:
    """The frames of a person, and where the eyes and the face fall in them."""
    extent = Extent.of(heads)
    crops = frames(extent, picture)
    band = titled(extent, picture)
    levels = {size: heights(heads, crop) for size, crop in crops.items()}
    eyes, face = heights(heads, band)
    out = {
        size: [[round(start / 1000, 2), round(end / 1000, 2)] for start, end in gone]
        for size, crop in (*crops.items(), ("titled", band))
        if (gone := exits(heads, crop, picture))
    }
    return {
        "crops": {size: list(crop) for size, crop in crops.items()},
        "eyes_y": {size: level[0] for size, level in levels.items()},
        "face_y": {size: list(level[1]) for size, level in levels.items()},
        "zoom_max": {size: closest(extent, crop, picture) for size, crop in crops.items()},
        "titled": {"crop": list(band), "eyes_y": eyes, "face_y": list(face),
                   "zoom_max": closest(extent, band, picture)},
        **({"sort": out} if out else {}),
    }
