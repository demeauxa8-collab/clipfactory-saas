"""Everything written on the clip, as one see-through picture per state.

What is written changes a few times a second, not at every frame. Each state is drawn once,
and shown from its first frame to its last: a word lands on the frame of its first sound.
"""

from __future__ import annotations

import math
import os
from collections.abc import Callable, Hashable, Sequence
from dataclasses import dataclass
from functools import lru_cache
from itertools import groupby, pairwise
from typing import Protocol

from PIL import Image, ImageChops, ImageDraw, ImageFilter

from .lettering import UNDER, WHITE, YELLOW, balanced, fitted, line, width
from .timeline import HEIGHT, WIDTH, Band, Caption, Card, Message, Timeline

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
_CARD_SIZES, _CARD_LEADING, _CARD_TRACKING = (40, 190), 1.06, -0.02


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
                line(text, "bold", size, WHITE, shadow=shadow, tracking=_CARD_TRACKING).from_left(
                    canvas, _CARD_LEFT, HEIGHT / 2 + (n - (len(rows) - 1) / 2) * leading)


@lru_cache(maxsize=32)
def card_layout(words: tuple[str, ...]) -> tuple[list[list[str]], int]:
    """The rows and the size that make the sentence the largest."""
    best: tuple[list[list[str]], int] = ([list(words)], 0)
    low, high = _CARD_SIZES
    # A number may hold a space: « 50 000 » is one word, and lands as one.
    whole = [word.replace(" ", "\u00a0") for word in words]
    for lines in range(1, min(len(words), 7) + 1):
        rows = [row.split(" ") for row in balanced(whole, lines, "bold", 100)]
        size = min(high, int(_CARD_TALL / (_CARD_LEADING * lines)),
                   *(fitted(" ".join(row), "bold", high, _CARD_WIDE, _CARD_TRACKING)
                     for row in rows))
        if size > best[1]:
            best = rows, size
    return best[0], max(low, best[1])


# A bubble that is written, then leaves. Written, it is the dark strip people type on their
# stories; sent, it turns white and rises to its place.
_BUBBLE_EDGE, _BUBBLE_WIDE = {"left": 72, "right": 912}, 760
_BUBBLE_PAD, _BUBBLE_ROUND, _BUBBLE_TAIL = (44, 32), 52, 14
_BUBBLE_LETTERS, _BUBBLE_LEADING, _BUBBLE_ROWS = 70, 1.22, 5
# Lower, the application writes the name and the title of the clip.
_BUBBLE_LOWEST = 1520
_DRAFT, _SENT, _INK = (0, 0, 0, _BAND_SHADE), (255, 255, 255, 255), (17, 17, 17)
_WHO_LETTERS, _WHO_GAP = 50, 16
_RISES, _RISES_FRAMES = 46, 5
# A word takes at most this many frames to type.
_TYPED_IN = 5


@dataclass(frozen=True)
class WrittenMessage:
    message: Message

    @property
    def first(self) -> int:
        return self.message.first

    @property
    def last(self) -> int:
        return self.message.last

    def phase(self, frame: int) -> Hashable:
        message = self.message
        if frame >= message.sent:
            return "sent", min(frame - message.sent, _RISES_FRAMES)
        typed = 0
        for word, after in zip(message.words, [*message.words[1:], None], strict=True):
            if word.first > frame:
                break
            until = after.first if after else message.sent
            took = max(1, min(_TYPED_IN, until - word.first))
            typed += math.ceil(len(word.text) * min(1.0, (frame - word.first + 1) / took))
        return "draft", typed

    def paint(self, canvas: Image.Image, phase: Hashable) -> None:
        state, step = phase  # type: ignore[misc]
        sent = state == "sent"
        rows, size = message_layout(tuple(word.text for word in self.message.words))
        leading = round(size * _BUBBLE_LEADING)
        (side, down), long = _BUBBLE_PAD, max(width(row, "medium", size) for row in rows)
        wide, tall = round(long) + 2 * side, leading * len(rows) + 2 * down
        left = _BUBBLE_EDGE[self.message.side] - (wide if self.message.side == "right" else 0)
        # What is left of the way up, slower and slower.
        rest = round(_RISES * (1 - step / _RISES_FRAMES) ** 3) if sent else _RISES
        top = min(self.message.y - tall // 2, _BUBBLE_LOWEST - _RISES - tall) + rest
        canvas.alpha_composite(
            _bubble(wide, tall, self.message.side, _SENT if sent else _DRAFT),
            (left - _BUBBLE_ROUND, top - _BUBBLE_ROUND))
        who = line(self.message.who, "bold", _WHO_LETTERS, WHITE)
        reach = width(self.message.who, "bold", _WHO_LETTERS)
        edge = left + 8 if self.message.side == "left" else left + wide - 8 - reach
        who.from_left(canvas, edge, top - _WHO_GAP - _WHO_LETTERS * 0.62)
        letters, x, y = (10 ** 6 if sent else step), 0.0, 0.0
        for n, row in enumerate(rows):
            shown = _so_far(row, letters)
            letters -= sum(map(len, row.split()))
            y = top + down + (n + 0.5) * leading
            if shown:
                line(shown, "medium", size, _INK if sent else WHITE, shadow=None).from_left(
                    canvas, left + side, y)
            x = left + side + width(shown, "medium", size)
            if letters <= 0:
                break
        if not sent:
            caret = Image.new("RGBA", (5, round(size * 0.98)), (*WHITE, 255))
            canvas.alpha_composite(caret, (round(x) + 5, round(y - size * 0.49)))


def _so_far(row: str, letters: int) -> str:
    """The row as it is after so many letters were typed, the spaces for free."""
    for n, letter in enumerate(row):
        letters -= letter != " "
        if letters < 0:
            return row[:n].rstrip()
    return row


@lru_cache(maxsize=32)
def message_layout(words: tuple[str, ...]) -> tuple[list[str], int]:
    """The rows of a bubble, as few as it can, and the size of its letters."""
    room, size = _BUBBLE_WIDE - 2 * _BUBBLE_PAD[0], _BUBBLE_LETTERS
    for lines in range(1, _BUBBLE_ROWS + 1):
        rows = balanced(words, lines, "medium", size)
        if max(width(row, "medium", size) for row in rows) <= room:
            break
    return rows, min(fitted(row, "medium", size, room) for row in rows)


@lru_cache(maxsize=8)
def _bubble(wide: int, tall: int, side: str, colour: tuple[int, int, int, int]) -> Image.Image:
    """A bubble with its shadow, and room around it for the shadow."""
    fine, around = 4, _BUBBLE_ROUND
    shape = Image.new("L", (wide * fine, tall * fine), 0)
    pen, round_, tail = ImageDraw.Draw(shape), _BUBBLE_ROUND * fine, _BUBBLE_TAIL * fine
    right, bottom = shape.width - 1, shape.height - 1
    pen.rounded_rectangle((0, 0, right, bottom), min(round_, bottom // 2), fill=255)
    corner = 0 if side == "left" else right - 2 * round_
    pen.rounded_rectangle(
        (corner, bottom - round_, corner + 2 * round_, bottom), tail, fill=255,
        corners=(False, False, side == "right", side == "left"))
    shape = shape.resize((wide, tall), Image.Resampling.LANCZOS)
    mask = Image.new("L", (wide + 2 * around, tall + 2 * around), 0)
    mask.paste(shape, (around, around))
    image = Image.new("RGBA", mask.size, (0, 0, 0, 0))
    if colour[3] == 255:
        # White on a white wall has no edge without it.
        shade = ImageChops.offset(mask, 0, 8).filter(ImageFilter.GaussianBlur(14))
        image.putalpha(shade.point(lambda v: round(v * 0.34)))
    paint = Image.new("RGBA", mask.size, (*colour[:3], 0))
    paint.putalpha(mask.point(lambda v: round(v * colour[3] / 255)))
    image.alpha_composite(paint)
    return image


def written(timeline: Timeline) -> list[Written]:
    """From the bottom to the top."""
    return [
        *(WrittenBand(band) for band in timeline.bands),
        *(WrittenCaption(caption, timeline.fps) for caption in timeline.captions),
        *(WrittenMessage(message) for message in timeline.messages),
        *(WrittenCard(card) for card in timeline.cards),
    ]


def draw(things: Sequence[Written], state: Sequence[tuple[int, Hashable]]) -> Image.Image:
    canvas = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    for n, phase in state:
        things[n].paint(canvas, phase)
    return canvas


def text_layer(
    timeline: Timeline, folder: str, stopped: Callable[[], bool] = lambda: False,
) -> list[tuple[str, int]]:
    """Draws every state of the texts. Returns the files in order, with their frames. ``stopped``
    is asked before each of them: a thread cannot be interrupted."""
    things = written(timeline)

    def state(frame: int) -> tuple[tuple[int, Hashable], ...]:
        there = [(n, thing) for n, thing in enumerate(things)
                 if thing.first <= frame < thing.last]
        if timeline.covered(frame):
            there = [(n, thing) for n, thing in there if isinstance(thing, WrittenCard)]
        elif any(isinstance(thing, WrittenMessage) for _, thing in there):
            # The bubble says the words: written twice, they are read once and a half.
            there = [(n, thing) for n, thing in there if not isinstance(thing, WrittenCaption)]
        return tuple((n, thing.phase(frame)) for n, thing in there)

    files: dict[tuple, str] = {}
    shown = []
    for key, frames in groupby(range(timeline.frames), state):
        if stopped():
            break
        if key not in files:
            files[key] = os.path.join(folder, f"text-{len(files):04d}.png")
            draw(things, key).save(files[key], compress_level=1)
        shown.append((files[key], sum(1 for _ in frames)))
    return shown
