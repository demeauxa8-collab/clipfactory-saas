"""Where the 9:16 crop looks while a face moves: a calm operator who knows the future.

The face is known a few times per second for the whole shot, so nothing has to be
chased. Among all the ways a crop could go through the shot, ``follow`` takes the one
that costs least, where looking away from the face, losing an eye, moving, starting to
move and stopping all have a price. What comes out is what a good operator does: stand
still while the face stays in the middle of the picture, move once and slowly when it
settles elsewhere, walk along with somebody who walks. A crop only jumps where the
source itself cuts to another picture.

Places are shares of the width of the source. Nothing here knows about video.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from itertools import pairwise

# Time between two instants the crop is planned at.
TICK_MS = 1000 / 6
# Step between two places the crop can take, as a share of the picture. The path is
# smoothed afterwards: nobody sees the steps.
_GRID = 0.005

# --- prices, for one tick, in widths of the crop --------------------------------
# The face may wander this far from the middle of the crop for next to nothing.
_CALM = 0.10
_CENTRED, _AWAY = 1.0, 70.0
# An eye at the edge of the crop or outside it is worth nearly any move.
_LOST, _LOST_FURTHER = 4.0, 40.0
_MOVING, _SPEED, _TURNING = 0.10, 1.1, 1.8
# On top of that, any move that starts: small corrections are worse than none.
_STARTING = 1.0
# A crop that jumps with a cut of the source shows when the two pictures are alike.
_JUMPING = 1.5
# Widths of the crop per second, and how many steps of speed one tick can add.
MAX_SPEED = 0.8
_MAX_TURN = 2
# Weights of the neighbours each planned place is averaged with: rounds the starts
# and the stops, half a second around them.
_SMOOTH = (1, 2, 3, 2, 1)

_FAR = float("inf")
_Row = list[float]


@dataclass(frozen=True)
class Tick:
    """What there is to see at one instant."""

    ms: float
    face: float | None  # where the crop would ideally look; None when nobody is seen
    low: float = 0.0  # from here to ``high``, a crop holds both eyes
    high: float = 1.0
    weight: float = 1.0  # how long this instant lasts, in ticks
    cut: bool = False  # the source changes camera there: same time as the tick before


def _price(tick: Tick, place: float, crop_width: float) -> float:
    """What it costs to look at ``place`` during this tick."""
    if tick.face is None:
        return 0.0
    off = abs(place - tick.face) / crop_width
    price = _CENTRED * off * off + _AWAY * max(0.0, off - _CALM) ** 2
    lost = max(tick.low - place, place - tick.high) / crop_width
    if lost > 1e-9:
        price += _LOST + _LOST_FURTHER * lost
    return price * tick.weight


def _shifted(row: _Row, by: int) -> _Row:
    """What each place costs when one comes to it from ``by`` places before."""
    if by >= 0:
        return [_FAR] * by + row[: len(row) - by]
    return row[-by:] + [_FAR] * -by


def _cheapest(table: Sequence[_Row]) -> tuple[float, int, int]:
    return min((min(row), v, row.index(min(row))) for v, row in enumerate(table))


def _plan(ticks: Sequence[Tick], *, crop_width: float) -> list[tuple[float, bool]]:
    """The centre of the crop at each tick, and whether it jumped there.

    Dynamic programming over (speed, place): the cheapest way to be everywhere at one
    tick gives the cheapest way to be everywhere at the next one.
    """
    steps = 2 * max(1, round((1 - crop_width) / _GRID / 2))  # the middle is one of them
    grid = (1 - crop_width) / steps
    places = [crop_width / 2 + index * grid for index in range(steps + 1)]
    unit = grid / crop_width * 1000 / TICK_MS  # one step per tick, as a speed
    top = max(1, int(MAX_SPEED / unit))
    speeds = [step * unit for step in range(-top, top + 1)]
    moving = [_MOVING + _SPEED * speed * speed if speed else 0.0 for speed in speeds]
    # For each speed, the speeds it can come from and the price of the change.
    turns = [
        [(u, _TURNING * unit * abs(v - u) + (_STARTING if u == top != v else 0.0))
         for u in range(len(speeds)) if abs(v - u) <= _MAX_TURN]
        for v in range(len(speeds))
    ]
    tables: list[list[_Row]] = []
    for tick in ticks:
        away = [_price(tick, place, crop_width) for place in places]
        if not tables:
            tables.append([
                [moving[v] + price + (_STARTING if v != top else 0.0) for price in away]
                for v in range(len(speeds))
            ])
            continue
        last = tables[-1]
        jump = _cheapest(last)[0] + _JUMPING if tick.cut else _FAR
        table = []
        for v in range(len(speeds)):
            by = 0 if tick.cut else v - top  # a cut takes no time
            ways = [[cost + turn for cost in _shifted(last[u], by)] for u, turn in turns[v]]
            table.append([
                min(jump, way) + moving[v] + price
                for way, price in zip(map(min, *ways), away, strict=True)
            ])
        tables.append(table)
    # Walk back from the cheapest end.
    _, v, p = _cheapest(tables[-1])
    path: list[tuple[float, bool]] = []
    for tick, last in zip(reversed(ticks), [*reversed(tables[:-1]), None], strict=True):
        if last is None:
            path.append((places[p], False))
            break
        source = p if tick.cut else p - (v - top)
        way = min((last[u][source] + turn, u) for u, turn in turns[v]) if (
            0 <= source < len(places)) else (_FAR, v)
        cost, *start = _cheapest(last)
        jumped = tick.cut and cost + _JUMPING < way[0]
        path.append((places[p], jumped))
        v, p = start if jumped else (way[1], source)
    return path[::-1]


def _smooth(centers: Sequence[float]) -> list[float]:
    """Round the starts and the stops. The ends stay where they are."""
    reach = len(_SMOOTH) // 2
    padded = [centers[0]] * reach + list(centers) + [centers[-1]] * reach
    return [
        sum(weight * padded[index + offset] for offset, weight in enumerate(_SMOOTH))
        / sum(_SMOOTH)
        for index in range(len(centers))
    ]


def _keys(stretch: Sequence[tuple[float, float]]) -> list[tuple[float, float]]:
    """The way of the crop between two jumps, as the fewest (ms, centre) pairs."""
    # A cut without a jump gives two ticks at the same time and place.
    points = list(dict(stretch).items())
    centers = [center for _, center in points]
    if max(centers) - min(centers) < _GRID / 2:
        return points[:1]
    smooth = _smooth(centers)
    return [
        (ms, center)
        for index, ((ms, _), center) in enumerate(zip(points, smooth, strict=True))
        # Inside a hold, only its two ends say something.
        if index in (0, len(points) - 1)
        or max(abs(smooth[index - 1] - center), abs(smooth[index + 1] - center)) > 1e-6
    ]


def follow(
    ticks: Sequence[Tick], *, crop_width: float
) -> list[tuple[int, list[tuple[float, float]]]]:
    """The crop through one shot: for each stretch without a jump, the index of its
    first tick and its keys ``(ms, centre)``, a single one when the crop stands still.
    """
    if not ticks:
        return []
    if 1 - crop_width < _GRID:  # the crop is as wide as the picture
        return [(0, [(ticks[0].ms, 0.5)])]
    path = _plan(ticks, crop_width=crop_width)
    starts = [index for index, (_, jumped) in enumerate(path) if jumped or index == 0]
    return [
        (first, _keys([
            (tick.ms, center)
            for tick, (center, _) in zip(ticks[first:end], path[first:end], strict=True)
        ]))
        for first, end in zip(starts, [*starts[1:], len(ticks)], strict=True)
    ]


# --- between two keys ------------------------------------------------------------


@dataclass(frozen=True)
class Glide:
    """The centre of the crop from ``start`` (s) on: a + b u + c u^2 + d u^3, where u
    is the time since then."""

    start: float
    a: float
    b: float = 0.0
    c: float = 0.0
    d: float = 0.0

    def at(self, seconds: float) -> float:
        u = seconds - self.start
        return self.a + u * (self.b + u * (self.c + u * self.d))


def glides(keys: Sequence[tuple[float, float]]) -> list[Glide]:
    """The curve through the keys: no corner, and never further than them.

    Monotone cubic interpolation (Fritsch-Butland): a hold stays perfectly still, and
    a move leaves it and reaches the next one with no speed.
    """
    times = [ms / 1000 for ms, _ in keys]
    centers = [center for _, center in keys]
    if len(keys) == 1:
        return [Glide(times[0], centers[0])]
    spans = [after - before for before, after in pairwise(times)]
    slopes = [(after - before) / span
              for (before, after), span in zip(pairwise(centers), spans, strict=True)]
    speeds = [slopes[0]]
    for (left, right), (h0, h1) in zip(pairwise(slopes), pairwise(spans), strict=True):
        if left * right <= 0:
            speeds.append(0.0)
        else:
            w0, w1 = 2 * h1 + h0, h1 + 2 * h0
            speeds.append((w0 + w1) / (w0 / left + w1 / right))
    speeds.append(slopes[-1])
    curve = [
        Glide(times[i], centers[i], speeds[i],
              (3 * slope - 2 * speeds[i] - speeds[i + 1]) / span,
              (speeds[i] + speeds[i + 1] - 2 * slope) / span**2)
        for i, (slope, span) in enumerate(zip(slopes, spans, strict=True))
    ]
    return [*curve, Glide(times[-1], centers[-1])]


def center_at(keys: Sequence[tuple[float, float]], ms: float) -> float:
    """Where a crop with these keys looks at ``ms``, held before and after them."""
    seconds = max(ms / 1000, keys[0][0] / 1000)
    return next(g for g in reversed(glides(keys)) if g.start <= seconds + 1e-9).at(seconds)
