"""Everything written on the clip, as one see-through picture per state.

What is written changes a few times a second, not at every frame. Each state is drawn once,
and shown from its first frame to its last: a word lands on the frame of its first sound.

Here is what is written, when, and where. What it looks like is decided in looks.py; how rows
are set and painted, in blocks.py.
"""

from __future__ import annotations

import math
import os
import re
from collections.abc import Hashable, Iterable, Iterator, Sequence
from dataclasses import dataclass, replace
from functools import cached_property
from itertools import groupby, pairwise
from typing import ClassVar, Protocol

from PIL import Image, ImageDraw

from .blocks import HEIGHT, TOGETHER, WIDTH, Rows, Setting, Shown, height, paint, set_in, spelled
from .bubble import WrittenMessage
from .lettering import UNDER, balanced
from .looks import AS_WRITTEN, LOOKS, Arrival, Bars, Look, Mark, Palette, Writing, palette
from .timeline import Band, Caption, Card, Timeline

# TikTok, Reels and Shorts lay their buttons over the right edge, in the lower half.
_BUTTONS_TOP, _BUTTONS_BOTTOM, _BUTTONS_LEFT = 880, 1640, 940
_LIMIT, _LIMIT_BESIDE_BUTTONS, _LIMIT_ON_STRIP = 960, 800, 1000
# How tall a text may be: from the hair to the eyes, from the chin to what the applications
# write under the clip, between two faces one above the other, and alone on the screen.
_OVER_THE_EYES, _UNDER_THE_CHIN, _BETWEEN_FACES, _ALONE = 290, 290, 150, 900
# Higher than this, a text is over the face, where the timeline writes what the clip counts.
_OVERHEAD = HEIGHT / 3

# The size of a caption counts the height of its line, as subtitle files do: ascent and descent
# of the face, 1.366 times the size of its letters.
_LINE_TO_LETTERS = 1 / 1.366

# What a thing does when it arrives: seconds, then share of its size.
_ARRIVES: dict[Arrival, tuple[tuple[float, float], ...]] = {
    "pop": ((0.0, 0.88), (0.08, 1.06), (0.16, 1.0)),
    "slam": ((0.0, 1.35), (0.08, 0.96), (0.14, 1.0)),
}


class Written(Protocol):
    """Something written for a while. ``phase`` names what it looks like on a frame."""

    kind: str
    first: int
    last: int

    def phase(self, frame: int) -> Hashable: ...

    def paint(self, canvas: Image.Image, phase: Hashable) -> None: ...


def room(y: float, writing: Writing) -> int:
    """How wide a row may be at this height without going under the buttons."""
    beside = _BUTTONS_TOP <= y <= _BUTTONS_BOTTOM
    if writing.strip:
        return _LIMIT_ON_STRIP
    if writing.left is not None:
        return (_BUTTONS_LEFT if beside else (WIDTH + _LIMIT) // 2) - writing.left
    return _LIMIT_BESIDE_BUTTONS if beside else _LIMIT


# --- words ------------------------------------------------------------------------------


@dataclass(frozen=True)
class Text:
    """Words around one height: all there from the start, or each as it is said."""

    kind: str
    first: int
    last: int
    lines: Rows
    writing: Writing
    colours: Palette
    fps: int
    y: float                          # their middle
    tall: float = math.inf
    said: tuple[int, ...] = ()        # when each word is said, for a look that shows it
    waiting: float = 1.0              # how much of a word is seen before
    now: Mark | None = None           # what the word the voice is on has
    counts: Mark | None = None        # what the word that counts has

    @cached_property
    def setting(self) -> Setting:
        return set_in(self.lines, self.writing, room(self.y, self.writing), self.tall)

    @property
    def height(self) -> float:
        return height(self.setting, self.writing)

    def phase(self, frame: int) -> Hashable:
        return (self._scale((frame - self.first) / self.fps),
                sum(first <= frame for first in self.said))

    def _scale(self, seconds: float) -> float:
        """The share of its size the text has, so long after it arrived."""
        for (a, small), (b, large) in pairwise(
                _ARRIVES[self.writing.arrives] if self.writing.arrives else ()):
            if seconds < b:
                return round(small + (large - small) * (seconds - a) / (b - a), 3)
        return 1.0

    def paint(self, canvas: Image.Image, phase: Hashable) -> None:
        scale, said = phase  # type: ignore[misc]
        setting = self.setting
        if scale != 1:
            setting = Setting(
                setting.rows, tuple(max(1, round(size * scale)) for size in setting.sizes))
        paint(canvas, setting, self.writing, self.colours, [*self._shown(said)], self.y)

    def _shown(self, said: int) -> Iterator[Shown]:
        words = [word for row in self.setting.rows for word in row]
        counts = _counts(words) if self.counts else None
        for n in range(len(words)):
            seen = self.waiting if self.said and n >= said else 1.0
            on = said and self.said[n] == self.said[said - 1]
            mark = self.now if on and self.now else self.counts if n == counts else None
            yield Shown(self.colours(mark.colour if mark else self.writing.colour), seen,
                        1 + mark.grows if mark else 1.0, mark.plate if mark else None)


def _counts(words: Sequence[str]) -> int:
    """The word that counts in a sentence: a number, or else the longest, what comes before an
    apostrophe left aside. The last one when several are as long."""
    def weight(n: int) -> tuple[bool, int, int]:
        letters = [letter for letter in words[n].rpartition("\u2019")[2] if letter.isalnum()]
        return any(letter.isdigit() for letter in letters), len(letters), n

    return max(range(len(words)), key=weight)


# --- bars to write on -----------------------------------------------------------------------


@dataclass(frozen=True)
class WrittenBars:
    bars: Bars
    timeline: Timeline
    texts: tuple[Text, ...]
    kind: ClassVar[str] = "bars"

    @property
    def first(self) -> int:
        return 0

    @property
    def last(self) -> int:
        return self.timeline.frames

    def phase(self, frame: int) -> Hashable:
        """Where the black starts and where it ends, from top to bottom."""
        if _stacked(self.timeline, frame):
            half = self._edge(frame, (HEIGHT + self.bars.seam) // 2, HEIGHT / 2)
            return ((HEIGHT - half, half),)
        return (0, self._edge(frame, self.bars.lid, 0)), (self.bars.foot, HEIGHT)

    def _edge(self, frame: int, rest: int, above: float) -> int:
        """The lower edge of a bar: as low as what is written on it, then back to its place,
        slower and slower."""
        edge = rest
        for text in self.texts:
            down = round(text.y + text.height / 2) + self.bars.pad
            if above <= text.y < above + _OVERHEAD and down > rest and text.first <= frame:
                left = 1 - max(0, frame - text.last + 1) / _CLOSES
                edge = max(edge, rest + round((down - rest) * max(0.0, left) ** 3))
        return edge

    def paint(self, canvas: Image.Image, phase: Hashable) -> None:
        shade, fade = Image.new("L", (1, HEIGHT), 0), self.bars.fade
        pen = ImageDraw.Draw(shade)
        for top, bottom in phase:  # type: ignore[attr-defined]
            for y in range(max(0, top - fade), min(HEIGHT, bottom + fade)):
                past = max(top - y, y - bottom + 1, 0) / (fade + 1)
                pen.point((0, y), round(self.bars.shade * (1 - past) ** 2 * (1 + 2 * past)))
        black = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        black.putalpha(shade.resize(canvas.size))
        canvas.alpha_composite(black)


# When what was written on it goes, a bar takes so many frames to close.
_CLOSES = 9


# --- what a timeline says, as its look writes it --------------------------------------------


def written(timeline: Timeline) -> list[Written]:
    """From the bottom to the top."""
    look = LOOKS[timeline.look] if timeline.look else AS_WRITTEN
    dressed = _Dressed(timeline, look, palette(timeline.accent or look.accent))
    texts = [*(dressed.title(band) for band in timeline.bands), *dressed.captions()]
    return [
        *([WrittenBars(look.bars, timeline, tuple(texts))] if look.bars else []),
        *texts,
        *(WrittenMessage(message) for message in timeline.messages),
        *(dressed.card(card) for card in timeline.cards),
    ]


@dataclass(frozen=True)
class _Dressed:
    timeline: Timeline
    look: Look
    colours: Palette

    def title(self, band: Band) -> Text:
        writing, places = self.look.title, self.look.places
        pad = writing.strip.pad if writing.strip else 0
        writing = replace(writing, size=writing.size or band.size)
        if band.bare and writing.strip:
            writing = replace(writing, strip=None, shadow=UNDER)
        rows = band.text.strip().split("\n")
        if places:
            # A sentence is cut where it suits its letters. Two sentences stay apart.
            rows = re.sub(r"\n(?![A-Z\u00c0-\u00dd«])", " ", band.text.strip()).split("\n")
        text = Text("title", band.first, band.last, tuple(spelled(row, writing) for row in rows),
                    writing, self.colours, self.timeline.fps, 0,
                    _OVER_THE_EYES if places else math.inf)
        if places and _stacked(self.timeline, band.first):
            return replace(text, y=HEIGHT / 2)
        top = places.title if places else min(band.y, HEIGHT - text.height - 2 * pad)
        return replace(text, y=top + pad + text.height / 2)

    def captions(self) -> list[Text]:
        captions = self.timeline.captions
        alone = [caption for caption in captions if caption.style != "word"]
        out = [self._screen([caption]) for caption in alone]
        for sentence in _sentences(captions):
            out += [self._screen(screen) for screen in self._cut(sentence)]
        counters = [text for text in out if text.kind == "counter"]
        # A note gives way to what the clip counts.
        return [text if text.kind != "note" else replace(text, y=max([text.y, *(
                    one.y + (one.height + text.height) / 2 + _APART for one in counters
                    if abs(one.y - text.y) < (one.height + text.height) / 2 + _APART
                    and one.first < text.last and text.first < one.last)]))
                for text in out]

    def _screen(self, captions: Sequence[Caption]) -> Text:
        """What captions that are shown together become."""
        look, one = self.look, captions[0]
        writing = {"word": look.captions, "big": look.big, "direction": look.note}[one.style]
        writing = replace(writing, size=writing.size or round(one.size * _LINE_TO_LETTERS))
        kind, y, tall = "caption", float(one.y), math.inf
        if places := look.places:
            tall = _UNDER_THE_CHIN
            if _stacked(self.timeline, one.first):
                tall = _BETWEEN_FACES
            elif one.style == "direction":
                kind, y = "note", places.note
            elif one.style == "big" and one.y < _OVERHEAD:
                kind = "counter"
            else:
                y = places.captions
        words = [(first, word) for caption in captions
                 for first, text in _said(caption, writing) for word in spelled(text, writing)]
        text = Text(kind, one.first, captions[-1].last, (tuple(word for _, word in words),),
                    writing, self.colours, self.timeline.fps, y, tall)
        if one.style != "word" or (look.said is None and look.waiting == 1):
            return text
        # Without the time of each word, a look lights none: it only knows when they start.
        timed = all(caption.words for caption in captions)
        return replace(text, said=tuple(first for first, _ in words), waiting=look.waiting,
                       now=look.said if timed else None)

    def _cut(self, sentence: Sequence[Caption]) -> list[Sequence[Caption]]:
        """The captions of a sentence over as few screens as they fit on, each about as long as
        the others: no word is left alone at the end."""
        if self.look.together is None:
            return [[caption] for caption in sentence]
        for count in range(1, len(sentence) + 1):
            lengths = [len(row) for row in balanced(
                [caption.text for caption in sentence], count, self.look.captions.face)]
            ends = [sum(lengths[:n]) for n in range(len(lengths) + 1)]
            screens = [sentence[a:b] for a, b in pairwise(ends)]
            if all(self._fits(self._screen(screen)) for screen in screens):
                break
        return screens

    def _fits(self, screen: Text) -> bool:
        return (len(screen.lines[0]) <= (self.look.together or 0)
                and min(screen.setting.sizes) == screen.writing.size)

    def card(self, card: Card) -> Text:
        writing = self.look.card
        if card.on == "black":
            writing = replace(writing, shadow=None)
        # A word lands as one, even a number with a space in it.
        words = [(word.first, " ".join(spelled(word.text, writing)).replace(" ", TOGETHER))
                 for word in card.words]
        return Text("card", card.first, card.last, (tuple(word for _, word in words),), writing,
                    self.colours, self.timeline.fps, HEIGHT / 2, _ALONE,
                    tuple(first for first, _ in words), 0.0, counts=self.look.counts)


# Between a note and what the clip counts.
_APART = 24


def _stacked(timeline: Timeline, frame: int) -> bool:
    return any(picture.first <= frame < picture.last and len(picture.views) == 2
               for picture in timeline.pictures)


def _said(caption: Caption, writing: Writing) -> list[tuple[int, str]]:
    """What a caption says, each part on the frame it is said."""
    if caption.words and writing.case:
        return [(word.first, word.text) for word in caption.words]
    return [(caption.first, caption.text)]


def _sentences(captions: Sequence[Caption]) -> Iterator[list[Caption]]:
    """The captions that run on. A silence, a full stop, another place or a word that hits ends
    them: a word that hits is never seen before it is said."""
    sentence: list[Caption] = []
    for caption in captions:
        if sentence:
            before = sentence[-1]
            if (caption.style != "word" or caption.first > before.last or caption.y != before.y
                    or before.words and before.words[-1].text[-1] in ".?!…"):
                yield sentence
                sentence = []
        if caption.style == "word":
            sentence.append(caption)
    if sentence:
        yield sentence


# --- drawing --------------------------------------------------------------------------------


def draw(things: Sequence[Written], state: Iterable[tuple[int, Hashable]]) -> Image.Image:
    canvas = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    for n, phase in state:
        things[n].paint(canvas, phase)
    return canvas


def state_of(
    things: Sequence[Written], timeline: Timeline, frame: int,
) -> tuple[tuple[int, Hashable], ...]:
    """What is seen on a frame, and what each thing looks like there."""
    there = [(n, thing) for n, thing in enumerate(things) if thing.first <= frame < thing.last]
    if timeline.covered(frame):
        there = [(n, thing) for n, thing in there if thing.kind in ("card", "bars")]
    elif any(thing.kind == "message" for _, thing in there):
        # The bubble says the words: written twice, they are read once and a half.
        there = [(n, thing) for n, thing in there if thing.kind in ("message", "title", "bars")]
    return tuple((n, thing.phase(frame)) for n, thing in there)


def text_layer(timeline: Timeline, folder: str) -> list[tuple[str, int]]:
    """Draws every state of the texts. Returns the files in order, with their frames."""
    things, shown = written(timeline), []
    files: dict[tuple, str] = {}
    for state, frames in groupby(
            range(timeline.frames), lambda frame: state_of(things, timeline, frame)):
        if state not in files:
            files[state] = os.path.join(folder, f"text-{len(files):04d}.png")
            draw(things, state).save(files[state], compress_level=1)
        shown.append((files[state], sum(1 for _ in frames)))
    return shown
