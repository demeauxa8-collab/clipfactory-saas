"""A text as rows, and what a look puts under them.

lettering.py draws one line. Here is where a text breaks, how large it is, and the strip, the
label or the marker behind its letters.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import lru_cache
from itertools import accumulate, combinations, pairwise

from PIL import Image, ImageChops, ImageDraw, ImageFilter

from .lettering import BLACK, Colour, balanced, line, width
from .looks import Palette, Plate, Spelling, Writing
from .timeline import WIDTH

# A space that never ends a row, and does not start another word.
TOGETHER = "\u00a0"
_SMALLEST = 12
# What rows cost to read: one more of them, one that ends where the sentence does not breathe,
# and rows that are not as long as each other. Those are what is seen first, and count for more
# in where a line breaks than in how many rows it has: letters would lose a third of their size.
_ONE_MORE, _CUT_SHORT, _UNEVEN = 0.05, 0.5, 3.3
# The small words of French: a sentence is badly cut after one. Subjects, articles and prepositions
# are said in one breath with the next word, as « mon », « ne » and « y » are. Conjunctions and
# auxiliaries only call for it, as « ça », « pas » and « très » do.
_SUBJECTS = frozenset("c elle elles il ils j je on tu".split())
_ARTICLES = frozenset("""
    ce ces cet cette chaque de des du est-ce la le les leur leurs ma me mes mon ne nos notre nous
    quel quelle quelles quelques quels sa se ses son ta te tes ton un une vos votre vous y
""".split())
_PREPOSITIONS = frozenset("""
    à au aux avec chez contre dans depuis en entre jusqu jusque par parce pendant pour sans sous
    sur vers
""".split())
_CONJUNCTIONS = frozenset("""
    car comme donc dont et lorsqu lorsque mais ni ou où puis puisqu puisque quand qu que qui si
""".split())
_AUXILIARIES = frozenset("""
    a ai aller as avaient avais avait es est lui ont pas sommes sont suis très va vais vas ça
    étaient étais était êtes
""".split())
_BOUND = _SUBJECTS | _ARTICLES | _PREPOSITIONS
_LEADING = _CONJUNCTIONS | _AUXILIARIES
# « le mode d\u2019emploi », « la femme de ménage »: one thing, in several words.
_OF = frozenset(("d", "de", "du"))
# « ne veut / pas » is read twice: what closes « ne » stays with its verb.
_NOT = frozenset(("pas", "plus", "jamais", "rien"))
_DENIED = re.compile(r"\bn(?:e|['\u2019]\S+)(?: \S+){0,3}$", re.IGNORECASE)


def spelled(text: str, spelling: Spelling | None) -> str:
    """A text as a look writes it, with the quotes and the spaces of French: « 15.000€ » is
    « 15 000 € », no row starts with a question mark, and no number is cut in two. Its words are
    what plain spaces separate."""
    text = " ".join(text.split())
    if spelling is None:
        return text
    text = re.sub(r"(?<=\d)\.(?=\d{3}(?!\d))|(?<=\d)(?=[€%])", " ", text.replace("'", "\u2019"))
    text = re.sub(r"(?<=\d) (?=\d{3}(?!\d))| (?=[?!:;€%»])|(?<=«) ", TOGETHER, text)
    if spelling == "bare":
        # Three dots alone are all there is to read.
        text = re.sub(rf"{TOGETHER}?[.,;:…]+(?= |$)", "", text) or text
    return " ".join(filter(None, text.split(" ")))


def _ends(word: str) -> tuple[str, str]:
    """The first and the last of what an apostrophe joins: « d\u2019emploi » is two words."""
    parts = re.split("['\u2019]", word.strip(f"«»{TOGETHER} .,;:?!…*"))
    return parts[0], parts[-1]


def leads(word: str) -> bool:
    """Whether a word only leads to the next: a marker does not stop on it."""
    return _ends(word)[1].lower() in _BOUND | _LEADING


def _closes(word: str, before: str) -> bool:
    return _ends(word)[1].lower() in _NOT and bool(_DENIED.search(before))


def pause(text: str, after: str) -> float:
    """How bad it is to cut a sentence between ``text``, all that comes before, and ``after``. The
    most inside a name, which is two capitals, or after « ne ». Then between an article and its
    noun, or a number and what it counts. 0 in most places, and less where a group of words
    starts: a clause, with its conjunction or its subject, more than a complement."""
    before, _, word = text.rpartition(" ")
    following = after.split(" ")[0]
    if word[-1:] in ".,;:?!…»":
        return -0.6
    (_, end), (start, _) = _ends(word), _ends(following)
    if (end[:1].isupper() and start[:1].isupper()) or end.lower() == "ne":
        return 1.6
    if (end.lower() in _BOUND or _closes(following, text)
            or (end[-1:].isdigit() and not leads(following))):
        return 1.2
    if start.lower() in _OF or (end.lower() in _LEADING and not _closes(word, before)):
        return 0.4
    if start.lower() in _CONJUNCTIONS | _SUBJECTS:
        return -0.6
    return -0.3 if start.lower() in _PREPOSITIONS else 0.0


@dataclass(frozen=True)
class Setting:
    rows: tuple[str, ...]
    size: int                 # of the letters


@lru_cache(maxsize=512)
def set_in(
    lines: tuple[str, ...], writing: Writing, size: int, wide: float, tall: float = math.inf,
    least: int = 0,
) -> Setting:
    """The text at ``size``, or at the largest one that fits.

    A row may be ``writing.squeeze`` times too long, and gets smaller. Longer, its line breaks,
    if that makes the letters larger. What a timeline asks for has as few rows as that takes, and
    the shortest there are. A look tries any number of them, and weighs the size of its letters
    against what its rows cost to read. Both take one more row rather than letters under ``least``.
    """
    side = writing.plate.side if writing.plate else 0.0
    dressed = writing.spelling is not None

    def long(row: str, at: int = size) -> float:
        """In shares of the room there is."""
        return (width(row, writing.face, at, writing.tracking) + 2 * side * at) / wide

    def on(rows: int, words: list[str]) -> Sequence[str]:
        if dressed:
            return _breathing(words, rows, long)
        return balanced(words, rows, writing.face, size)

    rows_of, best, ease = [1] * len(lines), Setting((), 0), (False, False, 0.0)
    while True:
        cut = [on(rows, text.split(" ")) for text, rows in zip(lines, rows_of, strict=True)]
        longest = [max(map(long, rows)) for rows in cut]
        fits = [size, *(int(size / one) for one in longest if one > 1)]
        if tall < math.inf:
            fits.append(_size_for(tall, sum(rows_of), writing))
        effort = 1.0
        if dressed:
            effort += sum(strain(rows) + _spread(rows, long) / one ** 2
                          for rows, one in zip(cut, longest, strict=True))
        reads = min(fits) * writing.squeeze >= size, min(fits) >= least, min(fits) / effort
        if reads > ease:
            best, ease = Setting(tuple(row for rows in cut for row in rows), min(fits)), reads
        breaks = [n for n, text in enumerate(lines)
                  if (dressed or longest[n] > writing.squeeze or size / longest[n] < least)
                  and rows_of[n] < min(writing.rows, len(text.split(" ")))]
        if not breaks:
            fit = max(_SMALLEST, best.size)
            # Where each letter is rounded to a pixel, small ones are wider than in proportion.
            while dressed and fit > _SMALLEST and max(long(row, fit) for row in best.rows) > 1:
                fit -= 1
            return Setting(best.rows, fit)
        rows_of[max(breaks, key=longest.__getitem__)] += 1


def strain(rows: Sequence[str]) -> float:
    """What it costs to read a line over so many rows: a little for each cut, nothing where the
    sentence breathes, and a lot where it should not be cut."""
    return sum(max(0.0, _ONE_MORE + _CUT_SHORT * pause(row, after))
               for row, after in pairwise(rows))


def _spread(rows: Sequence[str], long: Callable[[str], float]) -> float:
    """How far rows are from being as long as each other."""
    longs = [long(row) for row in rows]
    mean = sum(longs) / len(longs)
    return sum((one - mean) ** 2 for one in longs)


def _breathing(words: Sequence[str], count: int, long: Callable[[str], float]) -> Sequence[str]:
    """Words on so many rows, the way that is the easiest to read: cut where the sentence
    breathes, about as long as each other, and none much longer than there is room. Every way is
    tried: only a card has more than three rows, and it has sixteen words at most."""
    def cost(rows: Sequence[str]) -> float:
        longest = max(1.0, *map(long, rows))
        return longest * (1 + strain(rows) + _UNEVEN * _spread(rows, long) / longest ** 2)

    return min(([" ".join(words[a:b]) for a, b in pairwise((0, *cuts, len(words)))]
                for cuts in combinations(range(1, len(words)), count - 1)), key=cost)


def _leading(size: int, writing: Writing) -> float:
    # A strip has whole pixels, and so have its rows.
    return round(size * writing.leading) if writing.strip else size * writing.leading


def height(setting: Setting, writing: Writing) -> float:
    """With what the text stands on."""
    rows = _leading(setting.size, writing) * len(setting.rows)
    if writing.strip:
        return max(rows + 2 * writing.strip.pad, writing.strip.tall)
    if writing.plate:
        gap = _leading(setting.size, writing) - setting.size
        return rows - gap + 2 * writing.plate.above * setting.size
    return rows


def _size_for(tall: float, rows: int, writing: Writing) -> int:
    """The other way round: how large letters are, for so many rows to be so tall."""
    if writing.strip:
        return int((tall - 2 * writing.strip.pad) / (writing.leading * rows))
    if writing.plate:
        return int(tall / (writing.leading * (rows - 1) + 1 + 2 * writing.plate.above))
    return int(tall / (writing.leading * rows))


def paint(
    canvas: Image.Image, setting: Setting, writing: Writing, colours: Palette, y: float, *,
    words: int | None = None, marked: int | None = None, stroke: float = 1.0,
) -> None:
    """The text around ``y``: its first ``words``, or all of them, over what they stand on.
    ``marked`` is the word under the marker, and ``stroke`` how much of a marker is drawn."""
    size, leading = setting.size, _leading(setting.size, writing)
    if writing.strip:
        tall = round(height(setting, writing))
        band = Image.new("RGBA", (WIDTH, tall), (*colours(writing.strip.colour),
                                                 writing.strip.shade))
        # Not round(), whose halves go both ways: strips that touch would be a pixel apart.
        canvas.alpha_composite(band, (0, math.floor(y - tall / 2 + 0.5)))
    rows = [row.split(" ") for row in setting.rows]
    # The whole row has its place from the start: nothing moves when a word lands.
    lefts = [writing.left if writing.left is not None
             else WIDTH // 2 - round(_long(row, writing, size)) // 2 for row in setting.rows]
    middles = [y + (n - (len(rows) - 1) / 2) * leading for n in range(len(rows))]
    before = [0, *accumulate(map(len, rows))]
    if words is not None:
        rows = [row[:max(0, words - first)] for row, first in zip(rows, before, strict=False)]
    seen = [(" ".join(row), left, middle)
            for row, left, middle in zip(rows, lefts, middles, strict=True) if row]
    if writing.plate and seen:
        _lay(canvas, writing.plate, colours, size, stroke, [
            (left, middle, _long(text, writing, size)) for text, left, middle in seen])
    if writing.marker and marked is not None:
        n = max(n for n, first in enumerate(before[:-1]) if first <= marked)
        lead = " ".join([*rows[n][:marked - before[n]], ""])
        word = rows[n][marked - before[n]]
        start = _long(lead + word, writing, size) - _long(word, writing, size)
        _lay(canvas, writing.marker, colours, size, stroke, [
            (lefts[n] + start, middles[n], _long(word, writing, size))])
    for text, left, middle in seen:
        line(text, writing.face, size, colours(writing.colour), shadow=writing.shadow,
             tracking=writing.tracking).from_left(canvas, left, middle)


def _long(text: str, writing: Writing, size: int) -> float:
    return width(text, writing.face, size, writing.tracking)


def _lay(
    canvas: Image.Image, plate: Plate, colours: Palette, size: int, stroke: float,
    places: Sequence[tuple[float, float, float]],
) -> None:
    """One shape behind lines that touch, each given by its start, its middle and its length."""
    half = (0.5 + plate.above) * size
    boxes = [[left - plate.side * size, middle - half,
              left + long * stroke + plate.side * size, middle + half]
             for left, middle, long in places]
    # Two rows nearly as wide are as wide: a step of a few pixels looks like a mistake.
    for _ in boxes:
        for one, other in pairwise(boxes):
            if abs(one[0] - other[0]) < 0.62 * size:
                one[0] = other[0] = min(one[0], other[0])
                one[2] = other[2] = max(one[2], other[2])
    x, y = min(box[0] for box in boxes), min(box[1] for box in boxes)
    shape, margin = _shape([(a - x, b - y, c - x, d - y) for a, b, c, d in boxes],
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


def _shape(
    boxes: Sequence[Sequence[float]], round_: float, lean: float,
) -> tuple[Image.Image, int]:
    """Boxes as one shape, the corners between them as round as the outer ones, and the margin
    left around it."""
    wide, tall = max(box[2] for box in boxes), max(box[3] for box in boxes)
    margin = math.ceil(2 * round_ + (lean + 0.3) * tall)
    shape = Image.new("L", (round(wide) + 2 * margin, round(tall) + 2 * margin), 0)
    pen = ImageDraw.Draw(shape)
    for a, b, c, d in boxes:
        slip = lean * (d - b) / 2
        corners = (a + slip, b), (c + slip, b), (c - slip, d), (a - slip, d)
        pen.polygon([(x + margin, y + margin) for x, y in corners], fill=255)
    # Blurred, then cut at half: a corner is round on whichever side it is. The cut is as steep as
    # one pixel wants, for an edge that is neither soft nor jagged.
    blur = 0.62 * round_
    steep = blur * math.sqrt(2 * math.pi)
    return shape.filter(ImageFilter.GaussianBlur(blur)).point(
        lambda v: round(min(255, max(0, 127.5 + (v - 127.5) * steep)))), margin
