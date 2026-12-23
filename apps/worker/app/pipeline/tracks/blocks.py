"""Words set in rows, then painted: what they stand on first, the letters over all of it."""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
from itertools import pairwise

from PIL import Image, ImageChops, ImageDraw, ImageFilter

from .lettering import BLACK, Colour, Part, balanced, row, width
from .looks import Palette, Plate, Writing

WIDTH, HEIGHT = 1080, 1920

Rows = tuple[tuple[str, ...], ...]
# Where a row starts, its middle, its length and the size of its letters.
Place = tuple[float, float, float, int]

# A space that never ends a row.
TOGETHER = "\u00a0"
_SMALLEST = 12


def spelled(text: str, writing: Writing) -> tuple[str, ...]:
    """The words of a text as the look writes them, with the quotes and the spaces of French:
    no row starts with a question mark, and a number is never cut in two."""
    if writing.case is None:
        return tuple(text.split())
    text = " ".join(text.split()).replace("'", "\u2019")
    text = re.sub(r"(?<=\d) (?=\d{3}(?!\d))| (?=[?!:;€%»])|(?<=«) ", TOGETHER, text)
    if not writing.stops:
        text = re.sub(r"[.,;:…]+(?= |$)", "", text)
    if writing.case == "upper":
        text = text.upper()
    elif writing.case == "lower":
        text = text.lower()
    return tuple(text.split(" "))


# --- setting --------------------------------------------------------------------------


@dataclass(frozen=True)
class Setting:
    rows: Rows
    sizes: tuple[int, ...]    # of the letters, one for each row


def _long(words: Sequence[str], writing: Writing, size: int) -> float:
    """A row from its first letter to its last."""
    return (width(" ".join(words), writing.face, size, writing.tracking)
            + writing.spacing * size * (len(words) - 1))


def _wide(words: Sequence[str], writing: Writing, size: int) -> float:
    """A row with what goes past its letters on both sides."""
    past = max(writing.outline, writing.plate.side if writing.plate else 0.0)
    return _long(words, writing, size) + 2 * past * size


def _start(words: Sequence[str], n: int, writing: Writing, size: int) -> float:
    """Where a word of the row starts: exactly where it would if the row was drawn at once."""
    if n == 0:
        return 0.0
    first, before = words[n][0], " ".join(words[:n]) + " "
    return (width(before + first, writing.face, size, writing.tracking)
            - width(first, writing.face, size, writing.tracking) + writing.spacing * size * n)


def _tall(size: int, writing: Writing) -> float:
    # A strip has whole pixels, and so have its rows.
    return round(size * writing.leading) if writing.strip else size * writing.leading


def _large(setting: Setting) -> int:
    """How large a text looks: the size of its longest word. On a poster, « j\u2019ai » is never
    huge over a tiny « rencontré »."""
    longest = max(range(len(setting.rows)), key=lambda n: max(map(len, setting.rows[n])))
    return setting.sizes[longest]


def _sizes(rows: Rows, writing: Writing, wide: float, tall: float) -> tuple[int, ...]:
    """The largest letters that keep these rows inside the box."""
    asked = writing.size or _SMALLEST
    longs = [_wide(words, writing, asked) for words in rows]
    if writing.justified:
        # Every row as long as the block, and the block as large as the room allows.
        block = min(wide, tall / sum(writing.leading * asked / long for long in longs))
        return tuple(max(_SMALLEST, min(asked, int(asked * block / long))) for long in longs)
    size = min([asked, *(int(asked * wide / long) for long in longs if long > wide)])
    if tall < math.inf:
        size = min(size, int(tall / (writing.leading * len(rows))))
    return (max(_SMALLEST, size),) * len(rows)


@lru_cache(maxsize=512)
def set_in(lines: Rows, writing: Writing, wide: float, tall: float = math.inf) -> Setting:
    """The words at the largest size that fits, on as few rows as that takes.

    A row that is a little too long gets smaller, by ``writing.squeeze`` at most. Longer than
    that its line breaks, if that makes the letters larger."""
    counts, best = [1] * len(lines), None
    while True:
        cut = [balanced(line, n, writing.face) for line, n in zip(lines, counts, strict=True)]
        rows = tuple(words for line in cut for words in line)
        setting = Setting(rows, _sizes(rows, writing, wide, tall))
        if best is None or _large(setting) > _large(best):
            best = setting
        longest = [max(_wide(words, writing, writing.size or 0) for words in line) for line in cut]
        breaks = [n for n, line in enumerate(lines) if longest[n] > writing.squeeze * wide
                  and counts[n] < min(writing.rows, len(line))]
        if not breaks:
            return best
        counts[max(breaks, key=longest.__getitem__)] += 1


def height(setting: Setting, writing: Writing) -> float:
    return sum(_tall(size, writing) for size in setting.sizes)


def around(writing: Writing, size: int) -> float:
    """What a text stands on goes past its first row and its last by so many pixels."""
    if writing.strip:
        return writing.strip.pad
    return writing.plate.above * size if writing.plate else 0.0


# --- painting -------------------------------------------------------------------------


@dataclass(frozen=True)
class Shown:
    """How one word looks for now."""

    colour: Colour
    seen: float = 1.0         # 0: not there yet
    grown: float = 1.0
    plate: Plate | None = None


def paint(
    canvas: Image.Image, setting: Setting, writing: Writing, colours: Palette,
    shown: Sequence[Shown], y: float,
) -> None:
    """The rows around ``y``. ``shown`` says how each word looks, in the order they are read."""
    top = y - height(setting, writing) / 2
    if strip := writing.strip:
        rows_tall = max(height(setting, writing), strip.rows * _tall(max(setting.sizes), writing))
        (left, right), tall = strip.margins, round(rows_tall) + 2 * strip.pad
        shape, margin = _shape(((0, 0, WIDTH - left - right, tall),), strip.round, 0.0)
        _fill(canvas, shape.point(lambda v: round(v * strip.shade / 255)), colours(strip.colour),
              (left - margin, round(y - rows_tall / 2) - strip.pad - margin))
    # A row whose words look alike is drawn at once: letters fall on whole pixels, and a word
    # drawn on its own can fall on the next one.
    alike = len(set(shown)) == 1 and not writing.spacing
    looks, rows, marks, tiles = iter(shown), [], [], []
    for words, size in zip(setting.rows, setting.sizes, strict=True):
        long, middle = _long(words, writing, size), top + _tall(size, writing) / 2
        left = WIDTH // 2 - round(long) // 2 if writing.left is None else writing.left
        parts = []
        for n, now in enumerate([next(looks) for _ in words]):
            if not now.seen or (alike and n):
                continue
            word = " ".join(words) if alike else words[n]
            x, large = _start(words, n, writing, size), round(size * now.grown)
            wide, grown = (width(word, writing.face, px, writing.tracking) for px in (size, large))
            if now.plate:
                marks.append((now.plate, (left + x, middle, wide, size)))
            parts.append(Part(word, large, now.colour, x - (grown - wide) / 2, now.seen))
        if parts:
            rows.append((left, middle, long, size))
            tile = row(tuple(parts), writing.face, size, shadow=writing.shadow,
                       tracking=writing.tracking, outline=writing.outline)
            tiles.append((tile, left, middle))
        top += _tall(size, writing)
    if writing.plate and rows:
        _lay(canvas, writing.plate, colours, rows)
    for plate, place in marks:
        _lay(canvas, plate, colours, [place])
    for tile, left, middle in tiles:
        tile.from_left(canvas, left, middle)


def _lay(
    canvas: Image.Image, plate: Plate, colours: Palette, places: Sequence[Place],
) -> None:
    """One shape behind rows that touch."""
    edges = []
    for left, middle, long, size in places:
        half = (1.0 + 2 * plate.above) * size / 2
        edges.append([left - plate.side * size, middle - half,
                      left + long + plate.side * size, middle + half])
    # Two rows nearly as wide are as wide: a step of a few pixels looks like a mistake.
    size = max(place[3] for place in places)
    for _ in edges:
        for one, other in pairwise(edges):
            if abs(one[0] - other[0]) < 0.62 * size:
                one[0] = other[0] = min(one[0], other[0])
                one[2] = other[2] = max(one[2], other[2])
    x, y = min(edge[0] for edge in edges), min(edge[1] for edge in edges)
    shape, margin = _shape(tuple((a - x, b - y, c - x, d - y) for a, b, c, d in edges),
                           plate.round * size, plate.lean)
    at = round(x) - margin, round(y) - margin
    if plate.lifts:
        # White on a white wall has no edge without it.
        shade = ImageChops.offset(shape, 0, round(0.05 * size))
        shade = shade.filter(ImageFilter.GaussianBlur(0.10 * size))
        _fill(canvas, shade.point(lambda v: round(v * plate.lifts)), BLACK, at)
    _fill(canvas, shape, colours(plate.colour), at)


def _fill(canvas: Image.Image, shape: Image.Image, colour: Colour, at: tuple[int, int]) -> None:
    tile = Image.new("RGBA", shape.size, (*colour, 0))
    tile.putalpha(shape)
    cut = max(0, -at[0]), max(0, -at[1])
    canvas.alpha_composite(tile, (at[0] + cut[0], at[1] + cut[1]), cut)


@lru_cache(maxsize=64)
def _shape(
    boxes: tuple[tuple[float, float, float, float], ...], round_: float, lean: float,
) -> tuple[Image.Image, int]:
    """Boxes as one shape, the corners between them as round as the outer ones, and the margin
    left around it."""
    fine, wide, tall = 3, max(box[2] for box in boxes), max(box[3] for box in boxes)
    margin = math.ceil(2 * round_ + abs(lean) * tall + 0.3 * tall)
    size = (round(wide) + 2 * margin) * fine, (round(tall) + 2 * margin) * fine
    shape = Image.new("L", size, 0)
    pen = ImageDraw.Draw(shape)
    for box in boxes:
        a, b, c, d = (round((v + margin) * fine) for v in box)
        c, d = c - 1, d - 1    # Pillow fills the last point too
        slip = lean * (d - b) / 2
        pen.polygon([(a + slip, b), (c + slip, b), (c - slip, d), (a - slip, d)], fill=255)
    if round_ >= 1:
        # Blurred, then cut at half: a corner is round on whichever side it is.
        shape = shape.filter(ImageFilter.GaussianBlur(round_ * fine * 0.62))
        shape = shape.point(lambda v: 255 if v > 127 else 0)
    return shape.resize((size[0] // fine, size[1] // fine), Image.Resampling.BOX), margin
