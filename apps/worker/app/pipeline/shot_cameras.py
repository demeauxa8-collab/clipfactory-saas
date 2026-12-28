"""The cameras of a source, and the people who sit in front of them.

A talk is filmed by a few cameras that come back all the time. The cuts and the dissolves the
tool saw split the source into shots; this module says which shots come from the same camera,
and which face is the same person from one camera to another, without knowing any of them
beforehand.

A camera is told by its decor: the brightness of the picture on a coarse grid, without the
cells the people cover. Two shots are compared by the shape of the light, not by its level,
because the sun moves during an hour of filming.

A person is told by what they wear: the colours of the hair, of the skin and of the clothes,
then by the voice when two people are dressed alike (shot_voices.py). Nothing here is a
face print: these colours mean nothing outside of the video.

Times are in ms, places in shares of the picture.
"""

from __future__ import annotations

import math
from bisect import bisect_right
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from functools import cache, cached_property
from itertools import combinations, pairwise
from operator import attrgetter, itemgetter
from statistics import fmean, median, pstdev
from typing import Any

from .face_map import _SMALLEST, Face, Sample, Track, _face, _faces_swapped, _follow, _is_cut

# A piece shorter than this is a flash, or one step of an animated transition.
FLASH_MS = 400
# --- people in a shot -----------------------------------------------------------
# Seen for less than this share of the shot, or this much smaller than the main face, a face
# is somebody passing by, a portrait on a wall, or a mistake.
_PRESENCE, _SMALL = 0.12, 0.45
# Two tracks that are never seen together, this close (in widths of the face) and this much
# alike, are the same person who turned away for a while. Further, the clothes have to say so.
_SAME_PLACE, _SAME_SIZE, _MOVED = 1.3, 1.5, 3.5
# Two boxes this close at the same instant are the same head found twice.
_TWICE = 0.6
# A portrait on a card or on a wall never moves, and its eyelids even less. Measured on two
# talks, from one sixth of a second to the next: 0.008 of its size for a printed face, 0.014
# and more for somebody who listens; 0.0008 and 0.0035 for the lids.
_PRINTED_MOVES, _PRINTED_LIDS, _PRINTED_LEAST, _PRINTED_STEP_MS = 0.012, 0.002, 8, 150
# A small face right under the chin of a larger one is on their shirt: a print, a jewel, a
# microphone. Somebody further away would be hidden by the body.
_WORN_SIZE, _WORN_BESIDE, _WORN_BELOW = 0.65, 0.9, 1.6
# --- the decor ------------------------------------------------------------------
_COLUMNS, _ROWS = 16, 9
_CELLS = _COLUMNS * _ROWS
_TINT_COLUMNS, _TINT_ROWS = 4, 3
_LEAST_CELLS = 16
# Measured on two talks and on a street film of two hundred places: two shots of one place
# correlate over 0.8 with tints that differ by less than 1.6. The light of the day may change
# the tints more when the shape is nearly the same, and the shape more when the same people sit
# at the same places. Read on a few cells only, a shape says little.
_SAME_DECOR, _SAME_TINT = 0.8, 1.6
_SURE_DECOR, _SURE_TINT = 0.94, 3.2
_LIKELY_DECOR, _LIKELY_TINT = 0.45, 1.9
_ENOUGH_CELLS = 36
_COMPARED = 12  # shots of a camera a new one is compared with, the longest first
# --- the same person ------------------------------------------------------------
# What makes a difference: brightness, then the two colour signals, for the hair, the skin
# and the clothes. The sun changes the brightness of the clothes by 25 in an hour.
_SPREAD = ((28.0, 6.0, 6.0), (32.0, 6.0, 6.0), (35.0, 7.0, 7.0))
_PART_WEIGHT = (1.0, 0.7, 2.0)
_ALIKE = 1.15  # mean difference, in these units, under which two faces may be one person
# Two cameras that do not answer each other may show another day: a photograph, a piece of a TV
# show. The same clothes are then nearly the same colours. Measured on three talks: under 0.55 for
# the same person, over 0.75 for four archive pictures that had been given to somebody else.
_ALIKE_ELSEWHERE, _ANSWERS = 0.6, 4  # the second one: cuts from one camera to the other
# Two people of the same picture are two people: how different they are dressed says how much
# alike two pictures of one person have to be in this video. In a talk where they both wear black,
# the same person is under 0.57 from one camera to another, and the other one from 0.67 on.
_LESS_THAN_TWO, _ALIKE_LEAST = 0.85, 0.45
_BESIDE = 0.25  # a face this much smaller or rarer than the one next to it says nothing
_UNSEEN = 1.5  # what it is worth when the colours of one of them were never measured
# Somebody named is recognised by their clothes under this difference and within this time, when
# everybody else is this many times further.
_DRESSED, _DRESSED_MS, _NOBODY_ELSE = 0.5, 300_000, 1.8
# How well a voice model tells two seats apart, on moments it was not taught.
_OTHER_VOICE, _SAME_VOICE = 0.78, 0.64


@dataclass
class Sitter:
    """Somebody seen during one shot."""

    faces: list[tuple[float, Face]]
    seat: int = -1

    @cached_property
    def x(self) -> float:
        return median(face.center_x for _, face in self.faces)

    @cached_property
    def y(self) -> float:
        return median(face.y + face.height / 2 for _, face in self.faces)

    @cached_property
    def width(self) -> float:
        return median(face.width for _, face in self.faces)

    @cached_property
    def height(self) -> float:
        return median(face.height for _, face in self.faces)

    @cached_property
    def yaw(self) -> float:
        return median(face.yaw for _, face in self.faces)

    @cached_property
    def colours(self) -> tuple[tuple[float, ...] | None, ...]:
        return _colours([face for _, face in self.faces])


@dataclass
class View:
    """What one camera shows between two cuts."""

    start: float
    end: float
    samples: tuple[Sample, ...] = ()
    tones: tuple[float, ...] = ()
    sitters: list[Sitter] = field(default_factory=list)
    camera: int = -1  # an index, -1 for a flash or a transition

    @property
    def lasts(self) -> float:
        return self.end - self.start

    @cached_property
    def covered(self) -> tuple[bool, ...]:
        """The cells of the picture that people hide: all of the body, arms apart."""
        faces = [face for sitter in self.sitters for _, face in sitter.faces]
        faces = faces[::max(1, len(faces) // 40)]
        counts: Counter[int] = Counter()
        for face in faces:
            left, right = face.x - 0.75 * face.width, face.x + 1.75 * face.width
            top = face.y - 0.6 * face.height
            for cell in range(_CELLS):
                row, column = divmod(cell, _COLUMNS)
                if left <= (column + 0.5) / _COLUMNS <= right and (row + 0.5) / _ROWS >= top:
                    counts[cell] += 1
        return tuple(counts[cell] > 0.1 * len(faces) for cell in range(_CELLS))

    @cached_property
    def covered_tints(self) -> tuple[bool, ...]:
        high, wide = _ROWS // _TINT_ROWS, _COLUMNS // _TINT_COLUMNS
        return tuple(
            sum(self.covered[(row * high + i) * _COLUMNS + column * wide + j]
                for i in range(high) for j in range(wide)) > high * wide / 2
            for row in range(_TINT_ROWS) for column in range(_TINT_COLUMNS)
        )


@dataclass
class Seat:
    """Somebody in front of one camera, over all its shots."""

    camera: int
    sitters: list[Sitter] = field(default_factory=list)
    person: int = -1

    @property
    def lasts(self) -> int:
        return sum(len(sitter.faces) for sitter in self.sitters)

    @property
    def weight(self) -> float:
        """How much of the video this is: long and large."""
        return sum(len(sitter.faces) * sitter.height for sitter in self.sitters)

    @cached_property
    def colours(self) -> tuple[tuple[float, ...] | None, ...]:
        return _colours([face for sitter in self.sitters for _, face in sitter.faces])

    def forget(self) -> None:
        self.__dict__.pop("colours", None)


def _colours(faces: Iterable[Face]) -> tuple[tuple[float, ...] | None, ...]:
    """The usual colours of the hair, of the skin and of the clothes, None when unseen."""
    parts: tuple[list[tuple[float, ...]], ...] = ([], [], [])
    for face in faces:
        for part, colour in zip(parts, face.colours, strict=False):
            if len(colour) == 3:
                part.append(colour)
    return tuple(
        tuple(median(values) for values in zip(*part, strict=True)) if part else None
        for part in parts
    )


# --- the shots ------------------------------------------------------------------


def _cuts(window: dict, samples: Sequence[Sample], tall: float) -> list[float]:
    """The first picture of every new shot, in ms."""
    changes = window["changes"]
    cuts = {float(change["ms"]) for change in changes if _is_cut(change)}
    # A picture that melts into another is another shot from halfway on, unless a cut is as near
    # as a flash. The reports of before version 4 of the tool do not tell them.
    halfway = {float(melt["ms"]) for melt in window.get("melts", ())}
    cuts |= {ms for ms in halfway if all(abs(ms - cut) >= FLASH_MS for cut in cuts)}
    known = sorted(cuts)
    for before, after in pairwise([sample for sample in samples if sample.faces]):
        following = bisect_right(known, before.ms)
        if following < len(known) and known[following] <= after.ms:
            continue
        if _faces_swapped(before, after, tall):
            # Between two pictures of the same light: the largest change there was.
            between = [c for c in changes if before.ms < float(c["ms"]) <= after.ms]
            cuts.add(float(max(between, key=lambda c: c["amount"])["ms"]) if between
                     else after.ms)
    return sorted(cuts)


def views_of(window: dict, tall: float) -> list[View]:
    """The shots of one window of the report, flashes joined together."""
    start, end = float(window["start_ms"]), float(window["end_ms"])
    melts = [(float(m["start_ms"]), float(m["end_ms"])) for m in window.get("melts", ())]
    samples, tones = [], []
    for frame in window["frames"]:
        ms = float(frame["ms"])
        faces = (face for face in map(_face, frame["faces"]) if face.height >= _SMALLEST)
        samples.append(Sample(ms, tuple(faces)))
        if frame.get("tones"):
            tones.append((ms, tuple(map(float, frame["tones"]))))
    edges = [start, *(cut for cut in _cuts(window, samples, tall) if start < cut < end), end]
    views: list[View] = []
    first = 0
    for since, until in pairwise(edges):
        last = first
        while last < len(samples) and (samples[last].ms < until or until == end):
            last += 1
        inside = tuple(samples[first:last])
        first = last
        if until - since < FLASH_MS:
            if views and views[-1].lasts and views[-1].camera == -1 and not views[-1].samples:
                views[-1].end = until
            else:
                views.append(View(since, until))
            continue
        light = _alone([row for row in tones if since <= row[0] < until], melts, itemgetter(0))
        middle = tuple(
            median(column) for column in zip(*(row for _, row in light), strict=True))
        there = _sitters(_alone(inside, melts, attrgetter("ms")), tall)
        views.append(View(since, until, inside, middle, there, camera=0))
    return views


def _alone(found: Sequence[Any], melts: Sequence[tuple[float, float]], when: Callable) -> list[Any]:
    """What was measured while no other picture showed through: a face that comes or goes with a
    dissolve is not in the picture it dissolves into. All of it when there is nothing else."""
    return [x for x in found if not any(a < when(x) < b for a, b in melts)] or list(found)


def _sitters(samples: Sequence[Sample], tall: float) -> list[Sitter]:
    """The people of a shot, the most present first, without the background."""
    tracks = _follow(samples, tall)
    if not tracks:
        return []
    joined: list[list[Track]] = []
    for track in sorted(tracks, key=lambda t: -len(t.seen) * _tall(t)):
        home = next((group for group in joined if _one_person(group, track, tall)), None)
        if home is None:
            joined.append([track])
        else:
            home.append(track)
    people = [
        # The first track of a group is the longest: it wins where the head was found twice.
        Sitter(sorted({ms: face for track in reversed(group) for ms, face in track.seen}.items()))
        for group in joined
    ]
    people = [person for person in people if len(person.faces) >= _PRESENCE * len(samples)]
    people = [person for person in people
              if not any(_worn(person, other) for other in people if other is not person)]
    # A photo shown alone is what the shot is about; beside somebody, it is a thing.
    people = [person for person in people if not _printed(person)] or people
    largest = max((person.height for person in people), default=0.0)
    return [person for person in people if person.height >= _SMALL * largest]


def _worn(person: Sitter, other: Sitter) -> bool:
    """Is this face on the chest of somebody else?"""
    if person.height > _WORN_SIZE * other.height:
        return False
    seen = dict(other.faces)
    both = [(face, seen[ms]) for ms, face in person.faces if ms in seen]
    if len(both) < 0.6 * len(person.faces):
        return False
    aside = median(abs(small.center_x - face.center_x) / face.width for small, face in both)
    below = median((small.y - face.y) / face.height for small, face in both)
    return aside <= _WORN_BESIDE and 0.85 <= below <= 1 + _WORN_BELOW


def _printed(person: Sitter) -> bool:
    """Is this the picture of a face, and not a face?"""
    faces: list[tuple[float, Face]] = []
    for ms, face in person.faces:
        if not faces or ms - faces[-1][0] >= _PRINTED_STEP_MS:
            faces.append((ms, face))
    lids = [sum(face.lids) / 2 for _, face in faces if face.lids]
    if len(lids) < _PRINTED_LEAST:
        return False
    moves = median(
        max(abs(b.center_x - a.center_x) / person.width, abs(b.y - a.y) / person.height,
            abs(b.height - a.height) / person.height)
        for (_, a), (_, b) in pairwise(faces))
    return moves < _PRINTED_MOVES and pstdev(lids) < _PRINTED_LIDS


def _tall(track: Track) -> float:
    return median(face.height for _, face in track.seen)


def _one_person(group: Sequence[Track], track: Track, tall: float) -> bool:
    known = {ms: face for other in group for ms, face in other.seen}
    both = [(known[ms], face) for ms, face in track.seen if ms in known]
    if both and median(_apart(a, b, tall) for a, b in both) > _TWICE:
        return False  # two people seen together
    main = group[0]
    size = _tall(track) / _tall(main)
    if max(size, 1 / size) > _SAME_SIZE:
        return False
    # Where the person was last seen, and where this one shows up.
    travel = min(
        _apart(face, seen, tall)
        for _, face in (track.seen[0], track.seen[-1])
        for other in group for _, seen in (other.seen[0], other.seen[-1])
    )
    if travel <= _SAME_PLACE:
        return True
    if travel > _MOVED:
        return False
    clothes = unlike(*(_colours([face for other in tracks for _, face in other.seen])
                       for tracks in (group, [track])))
    return clothes is not None and clothes < 0.7 * _ALIKE


def _apart(one: Face, other: Face, tall: float) -> float:
    """How far two faces are, in widths of the larger one."""
    return math.hypot(
        one.center_x - other.center_x,
        (one.y + one.height / 2 - other.y - other.height / 2) * tall,
    ) / max(one.width, other.width)


# --- the cameras ----------------------------------------------------------------


def _tints_apart(one: View, other: View) -> float:
    """How far the tints of two decors are, where nobody hides them."""
    count = _TINT_COLUMNS * _TINT_ROWS
    gaps = [
        abs(one.tones[_CELLS + plane * count + cell] - other.tones[_CELLS + plane * count + cell])
        for plane in (0, 1) for cell in range(count)
        if not one.covered_tints[cell] and not other.covered_tints[cell]
    ]
    return fmean(gaps) if gaps else 0.0


def _shapes_alike(one: View, other: View) -> tuple[float, int]:
    """How much two decors have the same shape (correlation), and the number of cells this was
    read on: 0 when too few of them are seen in both."""
    cells = [cell for cell in range(_CELLS) if not one.covered[cell] and not other.covered[cell]]
    if len(cells) < _LEAST_CELLS:
        return 0.0, 0
    x, y = [one.tones[cell] for cell in cells], [other.tones[cell] for cell in cells]
    mx, my = fmean(x), fmean(y)
    x, y = [value - mx for value in x], [value - my for value in y]
    power = math.sqrt(sum(v * v for v in x) * sum(v * v for v in y))
    # A plain wall has no shape: the level of its light has to do.
    alike = 1 - abs(mx - my) / 25 if power < 9 * len(cells) else (
        sum(a * b for a, b in zip(x, y, strict=True)) / power)
    return alike, len(cells)


def _one_place(one: View, other: View) -> float:
    """How surely two shots come from the same camera, 0 when they do not."""
    if not one.tones or not other.tones:
        return 0.0
    tint = _tints_apart(one, other)
    if tint > max(_SAME_TINT, _SURE_TINT, _LIKELY_TINT):
        return 0.0  # most pairs of a film of many places, before the longer measure
    alike, cells = _shapes_alike(one, other)
    if alike >= _SAME_DECOR and tint <= _SAME_TINT and cells >= _ENOUGH_CELLS:
        return alike
    if alike >= _SURE_DECOR and tint <= (_SURE_TINT if cells >= _ENOUGH_CELLS else _SAME_TINT):
        return alike
    if alike >= _LIKELY_DECOR and tint <= _LIKELY_TINT and _framed_alike(one, other):
        return alike
    return 0.0


def _framed_alike(one: View, other: View) -> bool:
    """The same number of people, at the same places and of the same size."""
    if not one.sitters or len(one.sitters) != len(other.sitters):
        return False
    pairs = zip(sorted(one.sitters, key=lambda s: s.x), sorted(other.sitters, key=lambda s: s.x),
                strict=True)
    return all(
        abs(a.x - b.x) <= 0.9 * max(a.width, b.width)
        and (unlike(a.colours, b.colours) or 0.0) < _ALIKE
        and max(a.height / b.height, b.height / a.height) <= 1.2
        for a, b in pairs
    )


def find_cameras(views: Sequence[View]) -> list[list[View]]:
    """Give every shot its camera. The cameras come by the time they are on screen."""
    groups: list[list[View]] = []
    for view in sorted((v for v in views if v.camera >= 0), key=lambda v: -v.lasts):
        best, home = 0.0, None
        for group in groups:
            for other in group[:_COMPARED]:
                alike = _one_place(view, other)
                if alike > best:
                    best, home = alike, group
        if home is None:
            groups.append([view])
        else:
            home.append(view)
    groups.sort(key=lambda group: -sum(view.lasts for view in group))
    for number, group in enumerate(groups):
        for view in group:
            view.camera = number
        group.sort(key=lambda view: view.start)
    return groups


# --- the people -----------------------------------------------------------------


def unlike(
    one: Sequence[tuple[float, ...] | None], other: Sequence[tuple[float, ...] | None]
) -> float | None:
    """How different two people are dressed: 0 for the same, over 2 for no doubt, None when
    nothing was measured on both."""
    total = weights = 0.0
    for a, b, spread, weight in zip(one, other, _SPREAD, _PART_WEIGHT, strict=False):
        if a is None or b is None:
            continue
        gaps = [min(4.0, abs(x - y) / s) for x, y, s in zip(a, b, spread, strict=True)]
        total += weight * math.sqrt(fmean(gap * gap for gap in gaps))
        weights += weight
    return total / weights if weights else None


def find_seats(cameras: Sequence[Sequence[View]], tall: float) -> list[Seat]:
    """The people of each camera, shot after shot: by their place, then by their colours."""
    seats: list[Seat] = []
    for number, views in enumerate(cameras):
        here: list[Seat] = []
        for view in sorted(views, key=lambda v: -len(v.sitters) * 1e9 - v.lasts):
            free = list(here)
            for sitter in view.sitters:
                costs = [(_seat_cost(sitter, seat, tall), index)
                         for index, seat in enumerate(free)]
                cost, index = min(costs, default=(math.inf, -1))
                if cost > 1.0:
                    seat = Seat(number)
                    here.append(seat)
                else:
                    seat = free.pop(index)
                seat.sitters.append(sitter)
                seat.forget()
        for seat in here:
            for sitter in seat.sitters:
                sitter.seat = len(seats)
            seats.append(seat)
    return seats


def _seat_cost(sitter: Sitter, seat: Seat, tall: float) -> float:
    """Over 1, somebody else."""
    near = min(
        math.hypot(sitter.x - other.x, (sitter.y - other.y) * tall) / max(
            sitter.width, other.width)
        for other in seat.sitters
    )
    colours = (unlike(sitter.colours, seat.colours) or 0.0) / _ALIKE
    # The same place counts for the same person, unless the clothes say otherwise.
    return max(colours - 0.35, 0.0) + 0.25 * min(near, 3.0)


def find_people(
    seats: Sequence[Seat], cameras: Sequence[Sequence[View]],
    voices_apart: Callable[[Seat, Seat], float | None],
    told: Sequence[Sequence[int]] | None = None,
) -> int:
    """Give every seat its person, across the cameras. ``told``: groups of seats somebody
    who saw the pictures says are the same person; a seat left out joins one of them only when
    nobody else could be there.

    Two people of the same picture are two people, whatever their colours."""
    together = {
        (a.seat, b.seat) for views in cameras for view in views
        for a in view.sitters for b in view.sitters if a is not b
    }
    named = [list(group) for group in told or () if group]
    known = {index for group in named for index in group}
    left = [index for index, seat in enumerate(seats) if seat.sitters and index not in known]
    if named:
        left = _dressed_like(seats, named, left, together)

    @cache
    def between(a: int, b: int) -> tuple[float, float]:
        """How different two seats are, and what this is worth."""
        worth = float(max(1, min(seats[a].lasts, seats[b].lasts)))
        if (a, b) in together:
            return math.inf, worth
        colours = unlike(seats[a].colours, seats[b].colours)
        if colours is None:
            colours = _UNSEEN
        apart = voices_apart(seats[a], seats[b]) if colours < 2 * _ALIKE else None
        if apart is not None and apart >= _OTHER_VOICE:
            return math.inf, worth
        if apart is not None and apart <= _SAME_VOICE:
            colours *= 0.6
        return colours, worth

    two = [gap for a, b in together if a < b and min(
        seats[a].weight, seats[b].weight) > _BESIDE * max(seats[a].weight, seats[b].weight)
        and (gap := unlike(seats[a].colours, seats[b].colours)) is not None]
    alike = max(_ALIKE_LEAST, min(_ALIKE, _LESS_THAN_TWO * min(two, default=math.inf)))
    # The cameras of a talk answer each other. One that is hardly ever seen is of the same talk
    # when it shows somebody of it, dressed the same: the others who are there may be found by the
    # same rule as everybody else.
    answers = cuts_between(view for views in cameras for view in views)
    near = [pair for pair, times in answers.items() if times >= _ANSWERS]
    while True:
        place = joined(len(cameras), near)
        times: Counter[tuple[int, int]] = Counter()
        for (one, other), cuts in answers.items():
            times[min(place[one], place[other]), max(place[one], place[other])] += cuts
        groups = _settle(seats, left, between, place, alike)
        more = [pair for pair, cuts in times.items() if cuts >= _ANSWERS]
        more += [(place[seats[a].camera], place[seats[b].camera])
                 for group in groups for a, b in pairwise(group)]
        if all(one == other for one, other in more):
            break
        near += more
    groups = [*named, *groups]
    groups.sort(key=lambda group: -sum(seats[index].lasts for index in group))
    for person, group in enumerate(groups):
        for index in group:
            seats[index].person = person
    return len(groups)


def _settle(
    seats: Sequence[Seat], left: Sequence[int],
    between: Callable[[int, int], tuple[float, float]], place: Sequence[int], alike: float,
) -> list[list[int]]:
    """These seats, one group for each person. ``between``: how different two of them are, and
    what this is worth. ``place``: where each camera is. ``alike``: the difference under which two
    seats of the same place may be one person; elsewhere takes much more likeness."""
    def gap(a: int, b: int) -> tuple[float, float]:
        colours, worth = between(a, b)
        same = place[seats[a].camera] == place[seats[b].camera]
        return colours * worth / (alike if same else min(alike, _ALIKE_ELSEWHERE)), worth

    groups = [[index] for index in left]
    # Between two groups: the sum over their seats, so that joining them is an addition.
    gaps = {(i, j): gap(groups[i][0], groups[j][0])
            for i, j in combinations(range(len(groups)), 2)}
    weights = {i: seats[group[0]].weight for i, group in enumerate(groups)}
    # The pairs that may be one person: how long the shorter one is seen, then how alike they are.
    options: dict[tuple[int, int], tuple[float, float, int, int]] = {}

    def weigh(i: int, j: int) -> None:
        cost, worth = gaps[i, j]
        if cost <= worth:
            options[i, j] = -min(weights[i], weights[j]), cost / worth, i, j
        else:
            options.pop((i, j), None)

    for pair in gaps:
        weigh(*pair)
    while options:
        # The people seen the longest are settled first: a face of two seconds has to find its
        # place among them, and never takes the place of one of them.
        heaviest = min(options.values())[0]
        _, i, j = min(option[1:] for option in options.values() if option[0] <= 0.5 * heaviest)
        groups[i] += groups[j]
        groups[j] = []
        weights[i] += weights.pop(j)
        for pairs in (gaps, options):
            pairs.pop((i, j))
        for k in weights:
            if k != i:
                pair, gone = (min(i, k), max(i, k)), (min(j, k), max(j, k))
                one, other = gaps[pair], gaps.pop(gone)
                options.pop(gone, None)
                gaps[pair] = one[0] + other[0], one[1] + other[1]
                weigh(*pair)
    return [group for group in groups if group]


def joined(size: int, pairs: Iterable[tuple[int, int]]) -> list[int]:
    """A number for each of ``size`` things, the same one for both of every pair."""
    lots = list(range(size))
    for one, other in pairs:
        first, second = lots[one], lots[other]
        if first != second:
            lots = [first if lot == second else lot for lot in lots]
    return lots


def cuts_between(views: Iterable[View]) -> Counter[tuple[int, int]]:
    """How many times the source goes from one camera to another, somebody in both."""
    shown = sorted((view for view in views if view.camera >= 0 and view.sitters),
                   key=lambda view: view.start)
    return Counter(
        (min(a.camera, b.camera), max(a.camera, b.camera)) for a, b in pairwise(shown)
        if a.camera != b.camera)


def _dressed_like(
    seats: Sequence[Seat], groups: list[list[int]], left: Sequence[int],
    together: set[tuple[int, int]],
) -> list[int]:
    """Give the seats nobody looked at to the person who wears the same thing around that time,
    when one person only does. Answers the ones that stay alone: no name is better than a wrong
    one. Measured on a film of sixty faces a model had named: ten of them found their name this
    way, none a wrong one; without these limits, one in four was wrong."""
    alone, first = [], [list(group) for group in groups]
    for index in left:
        # For each person: the nearest of their clothes, of any time and of that time.
        ranked = []
        for who, group in enumerate(first):
            apart = any((index, a) in together for a in groups[who])
            gaps = [] if apart else [
                (gap, _between(seats[index], seats[a])) for a in group
                if (gap := unlike(seats[index].colours, seats[a].colours)) is not None]
            ranked.append((min((gap for gap, _ in gaps), default=math.inf), min(
                (gap for gap, ms in gaps if ms <= _DRESSED_MS), default=math.inf), who))
        gap, who = min((near, who) for _, near, who in ranked)
        other = min((any_time for any_time, _, one in ranked if one != who), default=math.inf)
        if gap <= _DRESSED and other >= _NOBODY_ELSE * gap + 0.1:
            groups[who].append(index)
        else:
            alone.append(index)
    return alone


def _between(one: Seat, other: Seat) -> float:
    """The time between two seats, in ms."""
    (a, b), (c, d) = ((min(s.faces[0][0] for s in seat.sitters),
                       max(s.faces[-1][0] for s in seat.sitters)) for seat in (one, other))
    return max(0.0, c - b, a - d)
