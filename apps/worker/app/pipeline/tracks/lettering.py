"""How letters look on a clip: which face, how a line is set, what lies under it.

Measured on published clips of the raw style, one frame after the other: Montserrat Bold in
lower case with a short hard shadow to the lower right, no outline; Helvetica for the strip
people write on their own stories; Apple's colour emojis, a third larger than the letters.

Drawn with Pillow and not with libass: libass ignores the colours of the emojis, and measures
its sizes on the line and not on the letter.

Which face and which colours is decided in looks.py. Nothing here knows the name of a look.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from functools import cache, lru_cache
from itertools import pairwise
from typing import Literal

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

Face = Literal["bold", "plain", "medium", "heavy", "poster", "lyric", "serif", "paper"]
Colour = tuple[int, int, int]

WHITE: Colour = (255, 255, 255)
BLACK: Colour = (0, 0, 0)
YELLOW: Colour = (232, 198, 48)

# Where clips are rendered first, then where the tests run. Every one of these faces has the
# accents, the quotes and the euro of French. A better one is one line to change.
_APPLE, _MORE = "/System/Library/Fonts/", "/System/Library/Fonts/Supplemental/"
_FILES: dict[Face, tuple[tuple[str, int], ...]] = {
    "bold": ((_APPLE + "Avenir Next.ttc", 0), ("DejaVuSans-Bold.ttf", 0)),
    "plain": ((_APPLE + "HelveticaNeue.ttc", 0), ("DejaVuSans.ttf", 0)),
    "medium": ((_APPLE + "HelveticaNeue.ttc", 10), ("DejaVuSans.ttf", 0)),
    "heavy": ((_APPLE + "Avenir Next.ttc", 8), ("DejaVuSans-Bold.ttf", 0)),
    "poster": ((_APPLE + "Avenir Next Condensed.ttc", 9), ("DejaVuSans-BoldOblique.ttf", 0)),
    "lyric": ((_APPLE + "HelveticaNeue.ttc", 1), ("DejaVuSans-Bold.ttf", 0)),
    "serif": ((_MORE + "Iowan Old Style.ttc", 1), ("DejaVuSerif-Bold.ttf", 0)),
    "paper": ((_APPLE + "Avenir Next.ttc", 2), ("DejaVuSans-Bold.ttf", 0)),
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


UNDER = Shadow()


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


@dataclass(frozen=True)
class Part:
    """Letters of a line that look alike."""

    text: str
    size: int
    colour: Colour
    x: float = 0.0            # where it starts, from the start of the line
    seen: float = 1.0         # 1: there. Less: it is still faint


def _ink(
    part: Part, face: Face, tracking: float, box: tuple[int, int], at: tuple[float, float],
    outline: int = 0,
) -> tuple[Image.Image, Image.Image]:
    """The letters of a part as a mask, and its emojis, on a picture of the size of the line."""
    letters, size = font(face, part.size), part.size
    ink, emojis = Image.new("L", box, 0), Image.new("RGBA", box, (0, 0, 0, 0))
    pen, (x, base) = ImageDraw.Draw(ink), at
    for emoji, text in _runs(part.text):
        cell = round(_EMOJI_CELL * size)
        tile = _emoji(text, cell) if emoji else None
        if tile is not None:
            x += (_EMOJI_ADVANCE - _EMOJI_CELL) * size / 2
            emojis.alpha_composite(
                tile, (round(x), round(base - _CAPITAL_MIDDLE * size - cell / 2)))
            x += (_EMOJI_ADVANCE + _EMOJI_CELL) * size / 2
        elif not tracking:
            pen.text((x, base), text, font=letters, fill=255, anchor="ls", stroke_width=outline)
            x += letters.getlength(text)
        else:
            for one, after in pairwise(text + " "):
                pen.text((x, base), one, font=letters, fill=255, anchor="ls", stroke_width=outline)
                x += letters.getlength(one + after) - letters.getlength(after) + tracking * size
    if part.seen < 1:
        ink = ink.point(lambda v: round(v * part.seen))
        emojis.putalpha(emojis.getchannel("A").point(lambda v: round(v * part.seen)))
    return ink, emojis


def _shade(under: Image.Image, size: int, shadow: Shadow) -> Image.Image:
    # The shadow is a hard copy: every point of the letter drags along the way down.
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
    return shade


@lru_cache(maxsize=192)
def row(
    parts: tuple[Part, ...], face: Face, size: int, *, shadow: Shadow | None = UNDER,
    tracking: float = 0.0, outline: float = 0.0,
) -> Tile:
    """One line over its shadow, as one picture. ``size`` is the one of the line: its parts may
    be larger or smaller, on the same baseline, and they share one shadow.

    The anchor is the middle of the line, halfway between what goes up and what goes down: two
    lines asked at the same height share a baseline."""
    up, down = font(face, size).getmetrics()
    largest, thick = max(part.size for part in parts), round(outline * size)
    margin = round(size * 0.7) + 2 + thick + 2 * (largest - size)
    long = max(part.x + width(part.text, face, part.size, tracking) for part in parts)
    box = (round(long) + 2 * margin, up + down + 2 * margin)
    base = margin + up
    paint = Image.new("RGBA", box, (0, 0, 0, 0))
    under = Image.new("L", box, 0)
    for part in parts:
        at = (margin + part.x, base)
        ink, emojis = _ink(part, face, tracking, box, at)
        coloured = Image.new("RGBA", box, (*part.colour, 0))
        coloured.putalpha(ink)
        coloured.alpha_composite(emojis)
        paint.alpha_composite(coloured)
        if thick:
            ink, _ = _ink(part, face, tracking, box, at, thick)
        under = ImageChops.lighter(under, ImageChops.lighter(ink, emojis.getchannel("A")))
    image = Image.new("RGBA", box, (0, 0, 0, 0))
    if shadow is not None:
        image.putalpha(_shade(under, size, shadow))
    if thick:
        rim = Image.new("RGBA", box, (*BLACK, 0))
        rim.putalpha(under)
        image.alpha_composite(rim)
    image.alpha_composite(paint)
    return Tile(image, box[0] // 2, margin + (up + down) // 2, margin)


def line(
    text: str, face: Face, size: int, colour: Colour = WHITE, *,
    shadow: Shadow | None = UNDER, tracking: float = 0.0,
) -> Tile:
    """A line that looks the same from end to end."""
    return row((Part(text, size, colour),), face, size, shadow=shadow, tracking=tracking)


def fitted(text: str, face: Face, size: int, limit: float, tracking: float = 0.0) -> int:
    """The size asked, or the largest one that keeps the line inside ``limit`` pixels."""
    long = width(text, face, size, tracking)
    return size if long <= limit else max(12, int(size * limit / long))


# Rows are cut on letters of this size: a text does not break elsewhere when it grows.
_MEASURED_AT = 100


def balanced(
    words: Sequence[str], lines: int, face: Face, *, even: bool = False,
) -> list[tuple[str, ...]]:
    """Words set on so many lines, the longest one as short as it can be. ``even``: each about
    as long as the others, which is not the same past two lines."""
    last = len(words)

    def cost(long: float, rest: float) -> float:
        return long ** 2 + rest if even else max(long, rest)

    @cache
    def best(start: int, left: int) -> tuple[float, tuple[int, ...]]:
        if left == 1:
            return cost(width(" ".join(words[start:]), face, _MEASURED_AT), 0.0), (last,)
        choices = []
        for cut in range(start + 1, last - left + 2):
            rest, cuts = best(cut, left - 1)
            long = width(" ".join(words[start:cut]), face, _MEASURED_AT)
            choices.append((cost(long, rest), (cut, *cuts)))
        return min(choices)

    _, cuts = best(0, max(1, min(lines, last)))
    return [tuple(words[a:b]) for a, b in pairwise((0, *cuts))]
