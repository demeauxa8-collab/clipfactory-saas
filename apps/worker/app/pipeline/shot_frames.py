"""The vertical frames of a person: how close, and where, without ever cutting the head.

A frame is ``(cx, cy, zoom)``: the centre of a 9:16 crop in shares of the source picture;
zoom 1 takes its whole height. Three sizes are given for a person, so that a cut or a slow
zoom has somewhere to go, and a fourth one that leaves room for a title.

The size of a frame is the size of the head in it, not a zoom: the same three words mean the
same thing in a close-up camera and in a wide one. The whole head stays in all of them, hair
and chin, with the room the editor takes when it moves closer inside a frame. Only a camera
that is already closer than that may lose the top of the hair, never the forehead.

Everything is chosen from all the places a head was seen at during a shot, never from one
picture. When somebody moves too much for one frame, ``parts`` says where they stay put.
"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import accumulate, pairwise
from statistics import median

Crop = tuple[float, float, float]
SIZES = ("wide", "medium", "close")

# Height of the head, from the top of the hair to the chin, in the vertical picture.
_HEAD = {"wide": 0.27, "medium": 0.36, "close": 0.47}
# Where the eyes go: the upper third. Under a title they go lower, for the band to lie on
# the hair and never on the eyebrows.
_EYES, _EYES_LOWEST, _EYES_HIGHEST = 0.335, 0.41, 0.27
_TITLED_EYES, _TITLED_LEAST, _TITLED_HEAD = 0.435, 0.41, 0.36
# The editor comes closer inside a frame: a slow push (x 1.10) or the other size of a jump
# cut (x 1.08). At its edges a frame keeps what the first of them would eat, and some air.
_TOP, _SIDE = 0.065, 0.05
# How much of the back of a head that is turned stays in: all of it from far, a third from
# near, where the face counts more.
_BACK = {"wide": 1.0, "medium": 0.6, "close": 0.35}
# The chin stays above the captions, which are written around 0.71 of the height.
_CHIN, _TITLED_CHIN = 0.66, 0.70
# In a camera that is already close, a closer size takes the air above the hair and brings
# the chin nearer to the captions. It never takes the hair.
_SNUG_TOP, _SNUG_CHIN = 0.035, 0.70
# Two sizes that differ by less look like a mistake. When the pixels of the source stop the
# closest one, the others stay this far behind it.
_STEP, _BEHIND = 1.12, {"wide": 1.42, "medium": 1.19, "close": 1.0}
# How many times a pixel of the source may be enlarged on a phone. Judged by eye at the size
# of a phone, on a small face of a 720p wide shot: 5.3 is still a face, 6.7 is a blur.
_ENLARGED = 5.3
_OUT_HEIGHT = 1920
# The first and the last hundredths of the places a head was seen at: a nod, a mistake.
_TAIL = 0.03

# Out of the frame for less than this is one picture measured wrong; back in it for less
# than that is still the same exit.
_LEAST_EXIT_MS, _EXIT_GAP_MS = 80.0, 300.0

# --- parts of a shot ------------------------------------------------------------
_LEAST_PART_MS, _LONGEST_PART_MS = 1600, 30_000
_PART_STEP_MS = 330
_PRICE = 0.0009  # what one more part costs, in squared shares of the picture x seconds


@dataclass(frozen=True)
class Head:
    """A head at one instant, in shares of the picture."""

    ms: float
    left: float
    right: float
    crown: float  # the top of the hair
    forehead: float  # the top of the face
    eyes: float
    chin: float
    face: tuple[float, float]  # its sides: from the ear to the nose when it is turned

    @property
    def middle(self) -> float:
        """Where a frame looks: between the face and the whole head, whose back is long."""
        return (sum(self.face) + self.left + self.right) / 4


@dataclass(frozen=True)
class Extent:
    """Everywhere a head goes during a stretch of a shot, but for a few pictures."""

    left: float
    right: float
    face: tuple[float, float]
    crown: float
    forehead: float
    chin: float
    middle: float
    eyes: float
    height: float  # of the head itself

    @classmethod
    def of(cls, heads: Sequence[Head]) -> Extent:
        def tail(values: Sequence[float], last: bool) -> float:
            ordered = sorted(values, reverse=last)
            return ordered[int(len(ordered) * _TAIL)]

        return cls(
            tail([h.left for h in heads], False), tail([h.right for h in heads], True),
            (tail([h.face[0] for h in heads], False), tail([h.face[1] for h in heads], True)),
            tail([h.crown for h in heads], False), tail([h.forehead for h in heads], False),
            tail([h.chin for h in heads], True),
            median(h.middle for h in heads), median(h.eyes for h in heads),
            median(h.chin - h.crown for h in heads),
        )

    def sides(self, back: float) -> tuple[float, float]:
        """From side to side: the face, and this share of the rest of the head."""
        return (min(self.face[0], self.face[0] + back * (self.left - self.face[0])),
                max(self.face[1], self.face[1] + back * (self.right - self.face[1])))


@dataclass(frozen=True)
class Picture:
    """What a source allows: its shape, its pixels, and the logos that never leave it."""

    aspect: float
    height: int
    logos: tuple[tuple[float, float, float, float], ...] = ()  # left, top, right, bottom

    @property
    def width(self) -> float:
        """Share of the picture a full-height frame keeps."""
        return min(1.0, 9 / 16 / self.aspect)

    @property
    def closest(self) -> float:
        return max(1.15, _ENLARGED * self.height / _OUT_HEIGHT)


def _near(wanted: float, low: float, high: float) -> float:
    """The closest place to ``wanted`` between two bounds, their middle when they cross."""
    return (low + high) / 2 if low > high else min(max(wanted, low), high)


def _frame(
    extent: Extent, zoom: float, picture: Picture, *, eyes: float, chin: float,
    top: float, back: float = 1.0,
) -> Crop:
    width, height = picture.width / zoom, 1 / zoom
    first, last = extent.sides(back)
    left = _near(extent.middle - width / 2, last - (1 - _SIDE) * width, first - _SIDE * width)
    left = min(max(0.0, left), 1 - width)
    upper = _near(extent.eyes - eyes * height, extent.chin - chin * height,
                  extent.crown - top * height)
    upper = min(max(0.0, upper), 1 - height)
    return round(left + width / 2, 4), round(upper + height / 2, 4), round(zoom, 3)


def _zoom_that_holds(
    extent: Extent, picture: Picture, *, top: float, chin: float, crown: float,
    back: float = 1.0,
) -> float:
    """The closest zoom with everything from ``crown`` to the chin and both sides inside."""
    first, last = extent.sides(back)
    return min(
        (chin - top) / max(0.02, extent.chin - crown),
        picture.width * (1 - 2 * _SIDE) / max(0.01, last - first),
    )


def frames(extent: Extent, picture: Picture) -> dict[str, Crop]:
    """The three sizes of a person who stays inside ``extent``."""
    out: dict[str, Crop] = {}
    before = 0.0
    for size in SIZES:
        back = _BACK[size]
        whole = min(picture.closest, _zoom_that_holds(
            extent, picture, top=_TOP, chin=_CHIN, crown=extent.crown, back=back))
        zoom = max(1.0, min(_HEAD[size] / max(0.02, extent.height), whole,
                            picture.closest / _BEHIND[size]))
        top, chin = _TOP, _CHIN
        if zoom < before * _STEP:
            # A size has to look like another one: closer, as long as the whole head stays.
            snug = min(picture.closest, _zoom_that_holds(
                extent, picture, top=_SNUG_TOP, chin=_SNUG_CHIN, crown=extent.crown, back=back))
            zoom = max(1.0, before, min(before * _STEP, max(whole, snug)))
            if zoom > whole + 1e-6:
                top, chin = _SNUG_TOP, _SNUG_CHIN
        before = zoom
        frame = _frame(extent, zoom, picture, eyes=_EYES, chin=chin, top=top, back=back)
        if size == "wide":
            frame = _lifted(extent, frame, whole, picture)
        out[size] = _without_logo(extent, frame, max(whole, zoom), picture)
    return out


def _lifted(extent: Extent, frame: Crop, whole: float, picture: Picture) -> Crop:
    """A frame of the whole height cannot go up or down: a little closer, the eyes can go
    where they belong."""
    zoom = frame[2]
    while zoom + 0.02 <= min(whole, 1.16):
        eyes = (extent.eyes - frame[1]) * zoom + 0.5
        if _EYES_HIGHEST <= eyes <= _EYES_LOWEST:
            break
        zoom += 0.02
        frame = _frame(extent, zoom, picture, eyes=_EYES, chin=_CHIN, top=_TOP)
    return frame


def titled(extent: Extent, picture: Picture) -> Crop:
    """The frame for a picture that carries a title band, from 0.22 to 0.31 of the height."""
    for back in _BACK.values():
        whole = min(picture.closest, _zoom_that_holds(
            extent, picture, top=_TOP, chin=_TITLED_CHIN, crown=extent.crown, back=back))
        # The eyes only go down when something is left above them in the source.
        room = _TITLED_EYES / max(0.05, extent.eyes)
        zoom = max(1.0, min(max(_TITLED_HEAD / max(0.02, extent.height), room), whole))
        frame = _frame(extent, zoom, picture, eyes=_TITLED_EYES, chin=_TITLED_CHIN,
                       top=_TOP, back=back)
        if (extent.eyes - frame[1]) * zoom + 0.5 >= _TITLED_LEAST:
            break  # otherwise the back of the head gives its place
    return _without_logo(extent, frame, max(whole, zoom), picture,
                         eyes=_TITLED_EYES, chin=_TITLED_CHIN)


def _cut_logo(frame: Crop, picture: Picture) -> tuple[float, float, float, float] | None:
    cx, cy, zoom = frame
    half, tall = picture.width / zoom / 2, 0.5 / zoom
    return next((
        logo for logo in picture.logos
        if cx + half > logo[0] and cx - half < logo[2]
        and cy + tall > logo[1] and cy - tall < logo[3]
    ), None)


def _without_logo(
    extent: Extent, frame: Crop, most: float, picture: Picture, *,
    eyes: float = _EYES, chin: float = _CHIN,
) -> Crop:
    """The nearest frame without a piece of logo: beside it, or a little closer and under
    it. The logo stays when it would cost the head its place."""
    if _cut_logo(frame, picture) is None:
        return frame
    zoom = frame[2]
    while zoom <= max(most, frame[2]) + 1e-6 and zoom <= frame[2] * 1.4:
        closer = _frame(extent, zoom, picture, eyes=eyes, chin=chin, top=_TOP)
        if (logo := _cut_logo(closer, picture)) is None:
            return closer
        width = picture.width / zoom
        for cx in (logo[0] - 0.002 - width / 2, logo[2] + 0.002 + width / 2):
            beside = (round(cx, 4), closer[1], closer[2])
            if (
                width / 2 <= cx <= 1 - width / 2 and _cut_logo(beside, picture) is None
                and cx - width / 2 <= extent.left - 0.02 * width
                and cx + width / 2 >= extent.right + 0.02 * width
            ):
                return beside
        zoom += 0.02
    return frame


def together(extents: Sequence[Extent], picture: Picture) -> Crop | None:
    """One frame for several people, when all the heads fit in it whole."""
    left, right = min(e.left for e in extents), max(e.right for e in extents)
    whole = Extent(
        left, right, (min(e.face[0] for e in extents), max(e.face[1] for e in extents)),
        min(e.crown for e in extents), min(e.forehead for e in extents),
        max(e.chin for e in extents), (left + right) / 2,
        median(e.eyes for e in extents), max(e.height for e in extents))
    zoom = _zoom_that_holds(
        whole, picture, top=_SNUG_TOP, chin=_SNUG_CHIN, crown=whole.crown, back=1.0)
    if picture.width * (1 - 2 * _SIDE) < right - left:
        return None
    zoom = min(max(1.0, zoom), picture.closest, _HEAD["medium"] / max(0.02, whole.height))
    return _frame(whole, max(1.0, zoom), picture, eyes=_EYES, chin=_SNUG_CHIN, top=_SNUG_TOP)


def closest(extent: Extent, frame: Crop, picture: Picture) -> float:
    """How far an editor may come closer around the centre of this frame before it cuts the
    hair, the chin or a side of the face."""
    cx, cy, zoom = frame
    first, last = extent.sides(0.0)
    room = [
        0.5 / max(0.01, cy - extent.crown), 0.24 / max(0.01, extent.chin - cy),
        picture.width / 2 / max(0.01, cx - first), picture.width / 2 / max(0.01, last - cx),
    ]
    return round(max(zoom, min(room)), 3)


def exits(heads: Sequence[Head], frame: Crop, picture: Picture) -> list[tuple[float, float]]:
    """When a side of the face or the forehead is out of this frame, in ms.

    Somebody who sways crosses a third of the picture in a second: no frame that stays still
    holds them, and the editor has to know when to show something else.
    """
    cx, cy, zoom = frame
    half, tall = picture.width / zoom / 2, 0.5 / zoom
    step = min(200.0, median([b.ms - a.ms for a, b in pairwise(heads)] or [200.0]))
    found: list[tuple[float, float]] = []
    for head in heads:
        if head.face[0] >= cx - half and head.face[1] <= cx + half \
                and head.forehead >= cy - tall - 1e-3:
            continue
        if found and head.ms - found[-1][1] <= _EXIT_GAP_MS:
            found[-1] = (found[-1][0], head.ms + step)
        else:
            found.append((head.ms, head.ms + step))
    return [(start, end) for start, end in found if end - start >= _LEAST_EXIT_MS]


def heights(heads: Sequence[Head], frame: Crop) -> tuple[float, tuple[float, float]]:
    """Where the eyes, then the top of the face and the chin fall in the vertical picture."""
    top = frame[1] - 0.5 / frame[2]

    def place(value: float) -> float:
        return round(min(1.0, max(0.0, (value - top) * frame[2])), 3)

    tops, chins = sorted(h.forehead for h in heads), sorted(h.chin for h in heads)
    tail = len(heads) // 10
    return place(median(h.eyes for h in heads)), (place(tops[tail]), place(chins[-1 - tail]))


def held(heads: Sequence[Head], frame: Crop, picture: Picture, *, hair: bool = False) -> float:
    """Share of the instants where the frame shows the whole face, or the whole head."""
    cx, cy, zoom = frame
    half, tall = picture.width / zoom / 2, 0.5 / zoom
    inside = sum(
        (h.crown if hair else h.forehead) >= cy - tall - 1e-3 and h.chin <= cy + tall + 1e-3
        and h.middle - 0.35 * (h.right - h.left) >= cx - half
        and h.middle + 0.35 * (h.right - h.left) <= cx + half
        for h in heads
    )
    return inside / len(heads)


def parts(heads: Sequence[Head], start: float, end: float) -> list[tuple[float, float]]:
    """The stretches (ms) where a person stays put: the fewest that explain the moves."""
    if end - start < 2 * _LEAST_PART_MS or len(heads) < 8:
        return [(start, end)]
    # Three instants a second are plenty for somebody who settles somewhere.
    places, last = [], -float("inf")
    for head in heads:
        if head.ms - last >= _PART_STEP_MS:
            places.append(head)
            last = head.ms
    times = [head.ms for head in places]
    edges = [start, *((a + b) / 2 for a, b in pairwise(times)), end]
    weights = [min(b - a, 700) / 1000 for a, b in pairwise(edges)]
    columns = [[head.middle for head in places], [0.7 * head.eyes for head in places]]
    total = [0.0, *accumulate(weights)]
    sums = [[0.0, *accumulate(x * w for x, w in zip(c, weights, strict=True))] for c in columns]
    squares = [0.0, *accumulate(
        sum(c[i] ** 2 for c in columns) * w for i, w in enumerate(weights))]
    best, origin = [0.0] + [float("inf")] * len(places), [0] * (len(places) + 1)
    for j in range(1, len(places) + 1):
        first = bisect_right(edges, edges[j] - _LONGEST_PART_MS, 0, j)
        for i in range(max(0, first - 1), j):
            if edges[j] - edges[i] < _LEAST_PART_MS or best[i] == float("inf"):
                continue
            weight = total[j] - total[i]
            spread = squares[j] - squares[i] - sum((s[j] - s[i]) ** 2 for s in sums) / weight
            if best[i] + spread + _PRICE < best[j]:
                best[j], origin[j] = best[i] + spread + _PRICE, i
    if best[-1] == float("inf"):
        return [(start, end)]
    cuts, j = [], len(places)
    while j > 0:
        cuts.append((edges[origin[j]], edges[j]))
        j = origin[j]
    return cuts[::-1]
