"""Everything written on the clip, as one see-through picture per state.

What is written changes a few times a second, not at every frame. Each state is drawn once,
and shown from its first frame to its last: a word lands on the frame of its first sound.
"""

from __future__ import annotations

import os
from collections.abc import Hashable, Sequence
from dataclasses import dataclass
from functools import lru_cache
from itertools import groupby, pairwise
from typing import Protocol

from PIL import Image

from .lettering import UNDER, WHITE, YELLOW, balanced, fitted, line, width
from .timeline import HEIGHT, WIDTH, Band, Caption, Card, Timeline

# TikTok, Reels and Shorts lay their buttons over the right edge, in the lower half.
_BUTTONS_TOP, _BUTTONS_BOTTOM = 880, 1640
_LIMIT, _LIMIT_BESIDE_BUTTONS = 960, 800

# Caption sizes count the height of the line, as subtitle files do: ascent and descent of the
# face, 1.366 times the size of its letters.
_LINE_TO_LETTERS = 1 / 1.366

_BAND_PAD, _BAND_LEADING, _BAND_SHADE, _BAND_LIMIT = 18, 1.28, 160, 1000

# A very big word hits: it overshoots, then settles. Seconds, then share of its size.
_POP = ((0.0, 0.88), (0.08, 1.06), (0.16, 1.0))


class Written(Protocol):
    """Something written for a while. ``phase`` names what it looks like on a frame."""

    first: int
    last: int

    def phase(self, frame: int) -> Hashable: ...

    def paint(self, canvas: Image.Image, phase: Hashable) -> None: ...


def limit(y: float) -> int:
    """How wide a centred line may be at this height without going under the buttons."""
    return _LIMIT_BESIDE_BUTTONS if _BUTTONS_TOP <= y <= _BUTTONS_BOTTOM else _LIMIT


@dataclass(frozen=True)
class WrittenBand:
    band: Band

    @property
    def first(self) -> int:
        return self.band.first

    @property
    def last(self) -> int:
        return self.band.last

    def phase(self, frame: int) -> Hashable:
        return 0

    def paint(self, canvas: Image.Image, phase: Hashable) -> None:
        band = self.band
        rows, size = [], band.size
        for row in band.text.strip().split("\n"):
            # A line that is a little long gets smaller; a very long one becomes two.
            words = row.split()
            lines = 2 if width(row, "plain", band.size) > 1.25 * _BAND_LIMIT else 1
            rows += balanced(words, lines, "plain", band.size)
        size = min(fitted(row, "plain", size, _BAND_LIMIT) for row in rows)
        leading = round(size * _BAND_LEADING)
        tall = leading * len(rows) + 2 * _BAND_PAD
        top = min(band.y, HEIGHT - tall)
        if not band.bare:
            strip = Image.new("RGBA", (WIDTH, tall), (0, 0, 0, _BAND_SHADE))
            canvas.alpha_composite(strip, (0, top))
        for n, row in enumerate(rows):
            line(row, "plain", size, WHITE, shadow=UNDER if band.bare else None).onto(
                canvas, WIDTH / 2, top + _BAND_PAD + (n + 0.5) * leading)


@dataclass(frozen=True)
class WrittenCaption:
    caption: Caption
    fps: int

    @property
    def first(self) -> int:
        return self.caption.first

    @property
    def last(self) -> int:
        return self.caption.last

    def phase(self, frame: int) -> Hashable:
        if self.caption.style != "big":
            return 1.0
        t = (frame - self.first) / self.fps
        for (a, small), (b, large) in pairwise(_POP):
            if t < b:
                return round(small + (large - small) * (t - a) / (b - a), 3)
        return 1.0

    def paint(self, canvas: Image.Image, phase: Hashable) -> None:
        caption = self.caption
        size, room = round(caption.size * _LINE_TO_LETTERS), limit(caption.y)
        colour = YELLOW if caption.style == "direction" else WHITE
        words = caption.text.split()
        rows = balanced(words, 2 if width(caption.text, "bold", size) > 1.3 * room else 1,
                        "bold", size)
        size = min(fitted(row, "bold", size, room) for row in rows)
        size = max(1, round(size * float(phase)))  # type: ignore[arg-type]
        leading = size * 1.16
        for n, row in enumerate(rows):
            line(row, "bold", size, colour).onto(
                canvas, WIDTH / 2, caption.y + (n - (len(rows) - 1) / 2) * leading)


# A sentence alone on the screen: as large as it can be, clear of the buttons on the right.
_CARD_LEFT, _CARD_WIDE, _CARD_TALL = 110, 830, 900
_CARD_SIZES, _CARD_LEADING, _CARD_TRACKING = (64, 190), 1.06, -0.02


@dataclass(frozen=True)
class WrittenCard:
    card: Card

    @property
    def first(self) -> int:
        return self.card.first

    @property
    def last(self) -> int:
        return self.card.last

    def phase(self, frame: int) -> Hashable:
        return sum(1 for word in self.card.words if word.first <= frame)

    def paint(self, canvas: Image.Image, phase: Hashable) -> None:
        rows, size = card_layout(tuple(word.text for word in self.card.words))
        shadow = UNDER if self.card.on == "face" else None
        leading, said = size * _CARD_LEADING, int(phase)  # type: ignore[call-overload]
        for n, row in enumerate(rows):
            # The whole row has its place from the start: nothing moves when a word lands.
            text = " ".join(row[:max(0, said)])
            said -= len(row)
            if text:
                tile = line(text, "bold", size, WHITE, shadow=shadow, tracking=_CARD_TRACKING)
                left = _CARD_LEFT + tile.x - round(0.7 * size if shadow else 0.35 * size) - 2
                tile.onto(canvas, left, HEIGHT / 2 + (n - (len(rows) - 1) / 2) * leading)


@lru_cache(maxsize=32)
def card_layout(words: tuple[str, ...]) -> tuple[list[list[str]], int]:
    """The rows and the size that make the sentence the largest."""
    best: tuple[list[list[str]], int] = ([list(words)], 0)
    low, high = _CARD_SIZES
    for lines in range(1, min(len(words), 7) + 1):
        rows = [row.split(" ") for row in balanced(words, lines, "bold", 100)]
        size = min(high, int(_CARD_TALL / (_CARD_LEADING * lines)),
                   *(fitted(" ".join(row), "bold", high, _CARD_WIDE, _CARD_TRACKING)
                     for row in rows))
        if size > best[1]:
            best = rows, size
    return best[0], max(low, best[1])


def written(timeline: Timeline) -> list[Written]:
    """From the bottom to the top."""
    return [
        *(WrittenBand(band) for band in timeline.bands),
        *(WrittenCaption(caption, timeline.fps) for caption in timeline.captions),
        *(WrittenCard(card) for card in timeline.cards),
    ]


def draw(things: Sequence[Written], state: Sequence[tuple[int, Hashable]]) -> Image.Image:
    canvas = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    for n, phase in state:
        things[n].paint(canvas, phase)
    return canvas


def text_layer(timeline: Timeline, folder: str) -> list[tuple[str, int]]:
    """Draws every state of the texts. Returns the files in order, with their frames."""
    things = written(timeline)

    def state(frame: int) -> tuple[tuple[int, Hashable], ...]:
        covered = timeline.covered(frame)
        return tuple((n, thing.phase(frame)) for n, thing in enumerate(things)
                     if thing.first <= frame < thing.last
                     and (not covered or isinstance(thing, WrittenCard)))

    files: dict[tuple, str] = {}
    shown = []
    for key, frames in groupby(range(timeline.frames), state):
        if key not in files:
            files[key] = os.path.join(folder, f"text-{len(files):04d}.png")
            draw(things, key).save(files[key], compress_level=1)
        shown.append((files[key], sum(1 for _ in frames)))
    return shown
