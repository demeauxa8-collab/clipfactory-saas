"""The beat, bent to meet the picture.

Music that is composed for a clip may choose its tempo, then lean on it: a little faster here, a
little slower there, and what happens on the screen falls on a beat. Nobody hears two per cent.
Everybody sees a cut that lands on the drum.

Positions are counted in sixteenths. ``choose`` tries every tempo of a style and keeps the one
that asks for the least: strong things on strong beats, little bending, few pictures moved. What
still falls a few hundredths of a second beside its sixteenth pulls that sixteenth to it, the way
a drummer leans on a note.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field, replace

import numpy as np

from .events import Event, Story

BAR = 16                              # sixteenths in a bar of four beats
# What it costs to put a gesture on each sixteenth of the bar.
PLACES = np.array([0, 2.4, 1.0, 2.4, .5, 2.4, 1.0, 2.4, .2, 2.4, 1.0, 2.4, .5, 2.4, 1.0, 2.4])
_BEND, _MOST_BEND = 0.02, 0.045       # a tempo change that costs one, and one that is refused
_LEAN_S = 0.022                       # how far one note may lean without anybody hearing it
_NEW_BAR = 1.0                        # a bar cut short so that a blow opens the next one
_MOVE = 0.5                           # for each 40 ms a picture moves
_LEFT_OUT = 3.4                       # an event the beat does not go through, times its weight
_NOT_LEFT_OUT = 5.2                   # the same for a word that hits, a card, a step of a counter
_LOST_COUNT = 0.6                     # a silence that does not last a whole number of beats
_SAID = ("word", "card", "count")
_ACROSS_A_STOP = 0.2                  # nobody counts in a silence
_SKIPS = 3
_HEARD = 0.03                         # from here on a bent beat begins to be heard
_TRIED = 10


@dataclass(frozen=True)
class Hit:
    """An event, and the sixteenth it falls on."""

    event: Event
    index: int                        # in Grid.times
    moved_ms: int = 0                 # how far its picture moves
    leans_ms: float = 0.0             # from the even beat to where it is played

    @property
    def at(self) -> float:
        return (self.event.at + self.moved_ms) / 1000


@dataclass(frozen=True)
class Grid:
    beat_s: float
    times: np.ndarray                 # when each sixteenth is played, seconds of the clip
    even: np.ndarray                  # the same before anything leans on them
    bars: tuple[int, ...]             # the sixteenth each bar opens on
    hits: tuple[Hit, ...]
    end: int                          # the sixteenth the clip ends on
    stops: tuple[tuple[int, int], ...] = field(default=())
    beside: tuple[Event, ...] = ()    # what falls between two sixteenths
    cost: float = 0.0
    story: Story | None = None        # with its free silences settled

    @property
    def bend(self) -> float:
        """The furthest a beat goes from the tempo, as a share of it, silences left out."""
        whole = [k for k in range(0, self.end - 3)
                 if not any(a < k + 4 and b > k for a, b in self.stops)]
        lengths = np.array([self.even[k + 4] - self.even[k] for k in whole]) / self.beat_s - 1
        return float(np.abs(lengths).max()) if len(whole) else 0.0

    def bar(self, index: int) -> tuple[int, int]:
        """The bar a sixteenth is in, and how far in it."""
        number = int(np.searchsorted(self.bars, index, "right")) - 1
        return number, index - self.bars[number]

    def bar_end(self, number: int) -> int:
        return self.bars[number + 1] if number + 1 < len(self.bars) else self.end


@dataclass(frozen=True)
class _Anchor:
    event: Event
    moves: tuple[int, ...]
    after_a_stop: bool = False


def _anchors(story: Story, move: bool) -> list[_Anchor]:
    """What the beat wants to go through, in order."""
    out = []
    for event in story.events:
        if any(stop.at + 60 < event.at < stop.back - 60 for stop in story.stops):
            continue                  # said in the silence
        back = any(abs(event.at - stop.back) <= 60 for stop in story.stops)
        may = event.moves if move and event.at > 400 and not back else (0,)
        out.append(_Anchor(event, may, back))
    known = [anchor.event.at for anchor in out]
    for stop in story.stops:
        if not any(abs(at - stop.back) <= 60 for at in known):
            out.append(_Anchor(Event(stop.back, "back", 3), (0,), True))
        if not any(abs(at - stop.at) <= 60 for at in known):
            out.append(_Anchor(Event(stop.at, "stop", 2), (0,)))
    out.append(_Anchor(Event(story.duration, "end", 2), (0,)))
    return sorted(out, key=lambda anchor: anchor.event.at)


def _bending(seconds: float, steps: int, sixteenth: float, silent: bool) -> float:
    """What it costs to play ``steps`` sixteenths in so many seconds."""
    share = max(0.0, abs(seconds - steps * sixteenth) - _LEAN_S) / (steps * sixteenth)
    if silent:
        return (share / _ACROSS_A_STOP) ** 2 if share <= _ACROSS_A_STOP else np.inf
    return (share / _BEND) ** 2 if share <= _MOST_BEND else np.inf


def _fit(anchors: Sequence[_Anchor], sixteenth: float) -> tuple[float, list[tuple]]:
    """The cheapest way through the events at one tempo. Everything is kept for each place in the
    bar at once; the choices are walked back from the end."""
    start = np.full((BAR, 1), np.inf)
    start[0, 0] = 0.0
    costs, tables = [start], [None]
    for i in range(1, len(anchors)):
        here = anchors[i]
        weight = here.event.weight / 2
        best = np.full((BAR, len(here.moves)), np.inf)
        table = np.zeros((BAR, len(here.moves), 5), int)   # from, steps, its move, its place, new
        skipped = 0.0
        for j in range(i - 1, max(-1, i - 2 - _SKIPS), -1):
            before = anchors[j]
            for m, move in enumerate(here.moves):
                for b, moved in enumerate(before.moves):
                    gap = (here.event.at + move - before.event.at - moved) / 1000
                    near = max(1, round(gap / sixteenth))
                    for steps in {max(1, near - 1), near, near + 1}:
                        price = _bending(gap, steps, sixteenth, here.after_a_stop)
                        if price == np.inf:
                            continue
                        came = np.roll(costs[j][:, b], steps) + (
                            price + skipped + _MOVE * abs(move) / 40)
                        for p in np.flatnonzero(came < best[:, m]):
                            best[p, m] = came[p]
                            table[p, m] = j, steps, b, (p - steps) % BAR, 0
            if before.after_a_stop or before.event.kind in ("start", "stop", "black"):
                break                 # these are never left out
            skipped += before.event.weight / 2 * (
                _NOT_LEFT_OUT if before.event.kind in _SAID else _LEFT_OUT)
        if here.event.kind == "end":  # it goes round: the last beat must be a whole one
            best += np.where(np.arange(BAR) % 4 == 0, np.where(np.arange(BAR) % 8, .4, 0), 2.5)[
                :, None]
        elif here.after_a_stop:       # the word that brings the music back opens a bar
            bare = best + np.where(np.arange(BAR) % 4 == 0, 0, _LOST_COUNT)[:, None]
            best = np.full_like(best, np.inf)
            for m in range(len(here.moves)):
                place = int(np.argmin(bare[:, m]))
                best[0, m] = bare[place, m]
                table[0, m] = [*table[place, m][:4], place != 0]
        else:
            bare = best.copy()
            best += PLACES[:, None] * weight
            for m in range(len(here.moves)):
                other = min((4, 8, 12), key=lambda p: bare[p, m])
                if bare[other, m] + _NEW_BAR < best[0, m]:
                    best[0, m] = bare[other, m] + _NEW_BAR
                    table[0, m] = [*table[other, m][:4], 1]
        costs.append(best)
        tables.append(table)
    place, m = (int(v) for v in np.unravel_index(int(np.argmin(costs[-1])), costs[-1].shape))
    total, path, i = float(costs[-1][place, m]), [], len(anchors) - 1
    if total == np.inf:
        return total, []
    while i:
        j, steps, b, came_from, new = (int(v) for v in tables[i][place, m])
        path.append((i, steps, anchors[i].moves[m], place, bool(new)))
        i, m, place = j, b, came_from
    return total, path[::-1]


def _even(count: int, anchors: Sequence[tuple[int, float, float]], sixteenth: float,
          breaks: Sequence[int]) -> np.ndarray:
    """Times of the sixteenths: near every anchor, and as even as a good drummer in between."""
    second = np.zeros((count - 2, count))
    for k in range(count - 2):
        if not any(k < b <= k + 2 for b in breaks):
            second[k, k:k + 3] = 1, -2, 1
    first = (np.eye(count, k=1) - np.eye(count))[:-1]
    for b in breaks:
        first[b - 1] = 0
    base = 400 * second.T @ second + 0.02 * first.T @ first
    right = 0.02 * sixteenth * (first.T @ np.ones(count - 1))
    pull = np.ones(len(anchors))
    times = np.zeros(count)
    for _ in range(8):                # what is close enough stops pulling
        matrix, vector = base.copy(), right.copy()
        for (k, at, weight), p in zip(anchors, pull, strict=True):
            matrix[k, k] += weight * p
            vector[k] += weight * p * at
        times = np.linalg.solve(matrix, vector)
        off = np.array([abs(times[k] - at) for k, at, _ in anchors])
        pull = np.where(off < 0.6 * _LEAN_S, 0.25, 1.0)
    return times


def choose(story: Story, beats_per_minute: tuple[float, float], *, move: bool = True) -> Grid:
    """The tempo of a style that asks the least of the clip, and the grid bent on its events."""
    low, high = beats_per_minute
    tempos = np.arange(low, high + 0.01, 0.5)
    ranked = sorted((_fit(_anchors(_settled(story, 60 / bpm), False), 15 / bpm)[0], bpm)
                    for bpm in tempos)
    best, least = None, np.inf
    for cost, bpm in ranked[:_TRIED]:
        if cost == np.inf:
            break
        grid = _bent(_settled(story, 60 / bpm), move, bpm)
        cost = grid.cost + max(0.0, (grid.bend - _HEARD) / 0.005)
        if cost < least:
            best, least = grid, cost
    if best is None:
        raise ValueError("no tempo of this style fits the clip")
    return best


def _settled(story: Story, beat: float) -> Story:
    """A silence that nothing ends lasts a whole number of beats: the foot goes on through it."""
    stops = tuple(replace(stop, back=stop.at + round(1000 * beat * max(1, round(
        (stop.back - stop.at) / 1000 / beat)))) if stop.free else stop for stop in story.stops)
    return replace(story, stops=stops)


def _bent(story: Story, move: bool, bpm: float) -> Grid:
    """The grid at one tempo, bent on what happens."""
    free = _anchors(story, move)
    sixteenth, index = 15 / bpm, 0
    cost, path = _fit(free, sixteenth)
    hits, bars = [(free[0].event, 0, 0)], [0]
    breaks: list[int] = []
    stops: list[tuple[int, int]] = []
    for i, steps, moved, place, _ in path:
        event, start = free[i].event, index
        index += steps
        if free[i].after_a_stop:
            breaks.append(index)
            stops.append((start, index))
        while bars[-1] + BAR < index:  # four beats to a bar, until a blow opens a new one
            bars.append(bars[-1] + BAR)
        if place == 0 and event.kind != "end" and index != bars[-1]:
            bars.append(index)
        hits.append((event, index, moved))
    end = hits.pop()[1]
    pulls = [(k, (event.at + moved) / 1000, 0.5 * event.weight) for event, k, moved in hits]
    even = _even(end + 1, [(0, 0.0, 400.0), *pulls[1:], (end, story.duration / 1000, 400.0)],
                 sixteenth, breaks)
    times = even.copy()
    done = []
    for event, k, moved in hits:
        at = (event.at + moved) / 1000
        times[k] = at
        done.append(Hit(event, k, moved, 1000 * (at - even[k])))
    # What the beat was not asked to go through may well be on it, or a picture may go to it.
    chosen = {event for event, _, _ in hits}
    beside = []
    for anchor in free[1:-1]:
        if anchor.event in chosen:
            continue
        near = [(abs(move), abs(even[k] - (anchor.event.at + move) / 1000), move, k)
                for move in anchor.moves
                for k in [int(np.argmin(np.abs(even - (anchor.event.at + move) / 1000)))]
                if all(hit.index != k for hit in done)]
        near = [item for item in near if item[1] <= _LEAN_S]
        if near:
            _, _, move, k = min(near)
            times[k] = (anchor.event.at + move) / 1000
            done.append(Hit(anchor.event, k, move, 1000 * float(times[k] - even[k])))
        else:
            beside.append(anchor.event)
    if bars[-1] + BAR < end:
        bars.extend(range(bars[-1] + BAR, end, BAR))
    return Grid(60 / bpm, times, even, tuple(bars), tuple(sorted(done, key=lambda h: h.index)),
                end, tuple(stops), tuple(beside), cost, story)
