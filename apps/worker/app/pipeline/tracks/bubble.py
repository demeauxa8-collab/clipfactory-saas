"""A sentence somebody is quoted for, typed in a bubble and then sent.

A drawing, the same under every look: a message looks like a message."""

from __future__ import annotations

import math
from collections.abc import Hashable
from dataclasses import dataclass
from functools import lru_cache
from typing import ClassVar

from PIL import Image, ImageChops, ImageDraw, ImageFilter

from .lettering import WHITE, balanced, fitted, line, width
from .timeline import Message

# A bubble that is written, then leaves. Written, it is the dark strip people type on their
# stories; sent, it turns white and rises to its place.
_BUBBLE_EDGE, _BUBBLE_WIDE = {"left": 72, "right": 912}, 760
_BUBBLE_PAD, _BUBBLE_ROUND, _BUBBLE_TAIL = (44, 32), 52, 14
_BUBBLE_LETTERS, _BUBBLE_LEADING, _BUBBLE_ROWS = 70, 1.22, 5
# Lower, the application writes the name and the title of the clip.
_BUBBLE_LOWEST = 1520
_DRAFT, _SENT, _INK = (0, 0, 0, 160), (255, 255, 255, 255), (17, 17, 17)
_WHO_LETTERS, _WHO_GAP = 50, 16
_RISES, _RISES_FRAMES = 46, 5
# A word takes at most this many frames to type.
_TYPED_IN = 5


@dataclass(frozen=True)
class WrittenMessage:
    message: Message
    kind: ClassVar[str] = "message"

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
        rows = [" ".join(row) for row in balanced(words, lines, "medium")]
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
