"""How letters look on a clip: which face, how a line is set, what lies under it.

Measured on published clips of the raw style, one frame after the other: Montserrat Bold in
lower case with a short hard shadow to the lower right, no outline; Helvetica for the strip
people write on their own stories; Apple's colour emojis, a third larger than the letters.

Drawn with Pillow and not with libass: libass ignores the colours of the emojis, and measures
its sizes on the line and not on the letter.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from functools import cache, lru_cache
from itertools import pairwise
from typing import Literal

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

Face = Literal["bold", "plain", "medium", "paper"]
Colour = tuple[int, int, int]

WHITE: Colour = (255, 255, 255)
BLACK: Colour = (0, 0, 0)
YELLOW: Colour = (232, 198, 48)

# Where clips are rendered first, then where the tests run.
_FILES: dict[str, tuple[tuple[str, int], ...]] = {
    "bold": (("/System/Library/Fonts/Avenir Next.ttc", 0), ("DejaVuSans-Bold.ttf", 0)),
    "plain": (("/System/Library/Fonts/HelveticaNeue.ttc", 0), ("DejaVuSans.ttf", 0)),
    "medium": (("/System/Library/Fonts/HelveticaNeue.ttc", 10), ("DejaVuSans.ttf", 0)),
    "paper": (("/System/Library/Fonts/Avenir Next.ttc", 2), ("DejaVuSans-Bold.ttf", 0)),
}
_EMOJI_FILES = (("/System/Library/Fonts/Apple Color Emoji.ttc", 160), ("NotoColorEmoji.ttf", 109))

# An emoji fills this much of the size of the letters, and takes a little more room.
_EMOJI_CELL, _EMOJI_ADVANCE = 1.26, 1.335
# The middle of a capital, above the line: where the eye centres an emoji.
_CAPITAL_MIDDLE = 0.36

_PICTURE = (
    "(?:[\u231a\u231b\u23e9-\u23fa\u25b6\u25c0\u2600-\u27bf\u2b00-\u2bff\U0001f000-\U0001f1e5"
    "\U0001f200-\U0001faff]|[\u00a9\u00ae\u203c-\u3299](?=\ufe0f))(?:\ufe0f|[\U0001f3fb-\U0001f3ff])*"
)
_EMOJI = re.compile(
    "([\U0001f1e6-\U0001f1ff]{2}|[0-9#*]\ufe0f?\u20e3"
    f"|{_PICTURE}(?:\u200d{_PICTURE})*[\U000e0020-\U000e007f]*)"
)


@dataclass(frozen=True)
class Shadow:
    """What makes white letters readable on a white wall, in shares of their size."""

    shift: float = 0.042
    blur: float = 0.012
    strength: float = 0.92
    # The references have no halo, and lose their words on a white jumper. This one cannot be
    # seen on a face, and saves white letters on beige wool.
    halo: float = 0.36
    halo_blur: float = 0.2
    # A black line all around the letters, so wide.
    edge: float = 0.0


UNDER = Shadow()
# Over other letters no shadow is enough: a denser one is smoke on a jumper. This line can hardly
# be seen on a phone, and sets the letters apart. Twice as wide, they look like a sticker.
EDGED = replace(UNDER, edge=0.04)


@dataclass(frozen=True)
class Tile:
    """A small picture, and the point of it that goes where the text was asked: the middle
    of the line, or its first letter ``start`` pixels from the left."""

    image: Image.Image
    x: int
    y: int
    start: int = 0

    def onto(self, canvas: Image.Image, x: float, y: float) -> None:
        left, top = round(x) - self.x, round(y) - self.y
        # Pillow refuses what sticks out to the left or to the top.
        cut = (max(0, -left), max(0, -top))
        if cut[0] < self.image.width and cut[1] < self.image.height:
            canvas.alpha_composite(self.image, (left + cut[0], top + cut[1]), cut)

    def from_left(self, canvas: Image.Image, x: float, y: float) -> None:
        self.onto(canvas, x + self.x - self.start, y)


@lru_cache(maxsize=256)
def font(face: Face, size: int) -> ImageFont.FreeTypeFont:
    for path, index in _FILES[face]:
        try:
            return ImageFont.truetype(path, size, index=index)
        except OSError:
            continue
    return ImageFont.load_default(size)  # type: ignore[return-value]


@lru_cache(maxsize=1)
def _emoji_font() -> tuple[ImageFont.FreeTypeFont, int] | None:
    for path, size in _EMOJI_FILES:
        try:
            return ImageFont.truetype(path, size), size
        except OSError:
            continue
    return None


@lru_cache(maxsize=128)
def _emoji(text: str, cell: int) -> Image.Image | None:
    found = _emoji_font()
    if found is None:
        return None
    face, size = found
    side = round(face.getlength(text)) or size
    tile = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    ImageDraw.Draw(tile).text((0, 0), text, font=face, embedded_color=True)
    return tile.resize((cell, cell), Image.Resampling.LANCZOS) if tile.getbbox() else None


def _runs(text: str) -> list[tuple[bool, str]]:
    """The text cut into letters and emojis. A family of four stays one emoji."""
    parts = _EMOJI.split(text)
    return [(n % 2 == 1, part) for n, part in enumerate(parts) if part]


def missing(text: str, face: Face = "bold") -> str:
    """The letters there is no drawing for: they would be empty boxes on the picture."""
    letters = font(face, 60)
    box = bytes(letters.getmask("\ufffe"))
    parts = [part for emoji, part in _runs(text) if not emoji or _emoji(part, 60) is None]
    return "".join(one for part in parts for one in part if bytes(letters.getmask(one)) == box)


@lru_cache(maxsize=4096)
def width(text: str, face: Face, size: int, tracking: float = 0.0) -> float:
    letters = font(face, size)
    total = 0.0
    for emoji, part in _runs(text):
        if emoji and _emoji_font():
            total += _EMOJI_ADVANCE * size
        else:
            total += letters.getlength(part) + tracking * size * len(part)
    return total


def widened(ink: Image.Image, reach: int) -> Image.Image:
    """Every point spread ``reach`` pixels around, in a square. What Pillow's MaxFilter gives,
    a hundred times faster: the widest of two shifted copies, then of two copies of that."""
    grown = Image.new("L", (ink.width + 2 * reach, ink.height + 2 * reach), 0)
    grown.paste(ink, (reach, reach))
    for right, down in ((1, 0), (0, 1)):
        span = 1
        while span < 2 * reach + 1:
            step = min(span, 2 * reach + 1 - span)
            grown = ImageChops.lighter(grown, ImageChops.offset(grown, -step * right, -step * down))
            span += step
    return grown.crop((0, 0, *ink.size))


def line(
    text: str, face: Face, size: int, colour: Colour = WHITE, *,
    shadow: Shadow | None = UNDER, tracking: float = 0.0,
) -> Tile:
    """One line of text. Its anchor is the middle of the line, halfway between what goes up
    and what goes down: two lines asked at the same height sit on the same baseline."""
    letters = font(face, size)
    up, down = letters.getmetrics()
    margin = round(size * (0.7 if shadow and shadow.halo else 0.35)) + 2
    long = width(text, face, size, tracking)
    box = (round(long) + 2 * margin, up + down + 2 * margin)
    ink, emojis = Image.new("L", box, 0), Image.new("RGBA", box, (0, 0, 0, 0))
    pen, base, x = ImageDraw.Draw(ink), margin + up, float(margin)
    for emoji, part in _runs(text):
        cell = round(_EMOJI_CELL * size)
        tile = _emoji(part, cell) if emoji else None
        if tile is not None:
            x += (_EMOJI_ADVANCE - _EMOJI_CELL) * size / 2
            emojis.alpha_composite(
                tile, (round(x), round(base - _CAPITAL_MIDDLE * size - cell / 2)))
            x += (_EMOJI_ADVANCE + _EMOJI_CELL) * size / 2
        elif not tracking:
            pen.text((x, base), part, font=letters, fill=255, anchor="ls")
            x += letters.getlength(part)
        else:
            for one, after in pairwise(part + " "):
                pen.text((x, base), one, font=letters, fill=255, anchor="ls")
                x += letters.getlength(one + after) - letters.getlength(after) + tracking * size
    image = Image.new("RGBA", box, (0, 0, 0, 0))
    if shadow is not None:
        # The shadow is a hard copy: every point of the letter drags along the way down.
        under = ImageChops.lighter(ink, emojis.getchannel("A"))
        shift = max(1, round(shadow.shift * size))
        dragged = under
        for step in range(1, shift + 1):
            dragged = ImageChops.lighter(dragged, ImageChops.offset(under, step, step))
        dragged = dragged.filter(ImageFilter.GaussianBlur(shadow.blur * size))
        shade = dragged.point(lambda v: round(v * shadow.strength))
        if shadow.halo:
            around = widened(under, round(0.08 * size))
            around = around.filter(ImageFilter.GaussianBlur(shadow.halo_blur * size))
            shade = ImageChops.lighter(shade, around.point(lambda v: round(v * shadow.halo)))
        if shadow.edge:
            edge = widened(under, max(1, round(shadow.edge * size)))
            edge = edge.filter(ImageFilter.GaussianBlur(shadow.blur * size))
            shade = ImageChops.lighter(shade, edge)
        image.putalpha(shade)
    paint = Image.new("RGBA", box, (*colour, 0))
    paint.putalpha(ink)
    image.alpha_composite(paint)
    image.alpha_composite(emojis)
    return Tile(image, box[0] // 2, margin + (up + down) // 2, margin)


def fitted(text: str, face: Face, size: int, limit: float, tracking: float = 0.0) -> int:
    """The size asked, or the largest one that keeps the line inside ``limit`` pixels."""
    long = width(text, face, size, tracking)
    return size if long <= limit else max(12, int(size * limit / long))


def balanced(words: Sequence[str], lines: int, face: Face, size: int) -> list[str]:
    """Words set on so many lines, the longest one as short as it can be."""
    last = len(words)

    @cache
    def best(start: int, left: int) -> tuple[float, tuple[int, ...]]:
        if left == 1:
            return width(" ".join(words[start:]), face, size), (last,)
        choices = []
        for cut in range(start + 1, last - left + 2):
            longest, cuts = best(cut, left - 1)
            choices.append((max(width(" ".join(words[start:cut]), face, size), longest),
                            (cut, *cuts)))
        return min(choices)

    _, cuts = best(0, max(1, min(lines, last)))
    return [" ".join(words[a:b]) for a, b in pairwise((0, *cuts))]
