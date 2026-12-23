"""The sheet of music of one clip: its bars, how hot each one is, what falls where.

A clip tells a story that climbs to the sentence it exists for. ``heat`` says how far it has got:
0 on the first image, 1 at the last stop. Every style reads it to know what may play yet."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .events import Story
from .grid import BAR, Grid, Hit
from .listen import Voice
from .sounds import SR

# A ladder with no wrong step: a counter climbs it whatever the chord below.
LADDER = (0, 3, 5, 7, 10, 12, 15, 17, 19, 22, 24)


@dataclass(frozen=True)
class Bar:
    number: int
    first: int                        # its first sixteenth
    length: int                       # how many it has: 16, unless a blow cut it short
    heat: float
    turn: int                         # which bar of the phrase, from 0; a stop starts again
    left: int                         # bars before the next stop, 0 for the last one

    @property
    def steps(self) -> range:
        return range(self.length)


@dataclass(frozen=True)
class Sheet:
    grid: Grid
    story: Story
    voice: Voice
    rng: np.random.Generator
    bars: tuple[Bar, ...]
    tonic: float                      # hertz, somewhere between 41 and 62
    frames: int

    def at(self, step: float) -> float:
        """When a sixteenth is played, in seconds. Halves and thirds are allowed."""
        low = int(np.floor(step))
        times = self.grid.times
        if low >= len(times) - 1:
            last = times[-1] - times[-2]
            return float(times[-1] + (step - len(times) + 1) * last)
        return float(times[low] + (step - low) * (times[low + 1] - times[low]))

    def lasts(self, step: float, steps: float) -> float:
        return max(0.02, self.at(step + steps) - self.at(step))

    def silent(self, step: float) -> bool:
        return step >= self.grid.end or any(a <= step < b for a, b in self.grid.stops)

    def heat(self, step: float) -> float:
        return heat_at(self.story, self.at(step))

    def hit(self, step: int) -> Hit | None:
        return next((hit for hit in self.grid.hits if hit.index == step), None)

    def busy(self, step: int, reach: int = 1) -> bool:
        """Something happens on the screen there, or right beside."""
        return any(abs(hit.index - step) <= reach for hit in self.grid.hits)

    def alone(self, step: float, steps: float = 4) -> bool:
        """Nobody speaks there."""
        a, b = int(self.at(step) * 100), int(self.at(step + steps) * 100)
        part = self.voice.speaks[a:max(a + 1, b)]
        return len(part) > 0 and float(part.mean()) < 0.35

    def count(self, step: float) -> int | None:
        """How far the counter on the screen has got, when there is one."""
        steps = [(e.at, e.step) for e in self.story.events if e.step is not None]
        if not steps:
            return None
        now = self.at(step) + 0.03
        return max((k for at, k in steps if at / 1000 <= now), default=0)

    def rung(self, step: int) -> int:
        """The note of a counter, in semitones: a ladder that ends on the tonic, wherever it
        starts."""
        steps = max((e.step for e in self.story.events if e.step is not None), default=step)
        top = 5 if steps <= 5 else 10
        return LADDER[max(0, top - max(0, steps - step))]

    @property
    def seconds(self) -> float:
        return self.frames / SR


def heat_at(story: Story, seconds: float) -> float:
    """0 at the first image, 1 at the last stop and after it. A stop on the way leaves the music
    hotter than it found it."""
    ms = seconds * 1000
    stops = [stop for stop in story.stops if stop.at > 0.3 * story.duration]
    top = stops[-1].at if stops else 0.92 * story.duration
    if ms >= top:
        return 1.0
    return float(min(1.0, max(0.0, ms / top)) ** 0.9)


def sheet(story: Story, grid: Grid, voice: Voice, tonic: float, seed: int, frames: int) -> Sheet:
    bars, turn = [], 0
    stops = [a for a, _ in grid.stops] + [grid.end]
    backs = {b for _, b in grid.stops}
    for number, first in enumerate(grid.bars):
        length = grid.bar_end(number) - first
        if length <= 0:
            continue
        if first in backs or not bars:
            turn = 0
        elif bars[-1].length >= BAR // 2:
            turn += 1                 # a bar cut short does not move the harmony
        ahead = min(stop for stop in stops if stop > first)
        left = sum(1 for other in grid.bars if first < other < ahead)
        middle = grid.times[min(first + length // 3, len(grid.times) - 1)]
        bars.append(Bar(number, first, length, heat_at(story, float(middle)), turn, left))
    return Sheet(grid, story, voice, np.random.default_rng(seed), tuple(bars), tonic, frames)


def tonic_of(height: float, step: float, low: float = 41.0) -> float:
    """The key of the clip, counted from the voice: ``step`` semitones under its usual pitch,
    brought down to the lowest octave a drum and a bass can share."""
    tonic = height / 2 ** (step / 12)
    while tonic >= 2 * low:
        tonic /= 2
    while tonic < low:
        tonic *= 2
    return tonic
