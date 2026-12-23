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
from collections.abc import Callable, Hashable, Iterable, Iterator, Sequence
from dataclasses import dataclass, replace
from functools import cached_property
from itertools import groupby, pairwise
from typing import ClassVar, Protocol

from PIL import Image

from .blocks import (
    HEIGHT,
    TOGETHER,
    WIDTH,
    Rows,
    Setting,
    Shown,
    around,
    height,
    paint,
    set_in,
    spelled,
)
from .bubble import WrittenMessage
from .lettering import UNDER, balanced
from .looks import (
    AS_WRITTEN,
    LOOKS,
    OVERHEAD,
    Arrival,
    Bars,
    Look,
    Palette,
    Writing,
    palette,
)
from .timeline import Band, Caption, Card, Timeline

# TikTok, Reels and Shorts lay their buttons over the right edge, in the lower half.
_BUTTONS_TOP, _BUTTONS_BOTTOM, _BUTTONS_LEFT = 880, 1640, 940
_LIMIT, _LIMIT_BESIDE_BUTTONS, _LIMIT_ON_STRIP = 960, 800, 1000
# How tall a text may be: from the hair to the eyes, from the chin to what the applications
# write under the clip, between two faces one above the other, and alone on the screen.
_OVER_THE_EYES, _UNDER_THE_CHIN, _BETWEEN_FACES, _ALONE = 290, 290, 160, 900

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
    beside, left = _BUTTONS_TOP <= y <= _BUTTONS_BOTTOM, writing.left
    if (strip := writing.strip) and left is not None:
        return WIDTH - strip.margins[1] - left - (left - strip.margins[0])
    if strip:
        return _LIMIT_ON_STRIP
    if left is not None:
        return (_BUTTONS_LEFT if beside else (WIDTH + _LIMIT) // 2) - left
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
    said: tuple[int, ...] = ()        # when each word is said, for a writing that shows it
    hits: frozenset[int] = frozenset()    # the words that hit

    @cached_property
    def setting(self) -> Setting:
        return set_in(self.lines, self.writing, room(self.y, self.writing), self.tall)

    @property
    def height(self) -> float:
        """With what the text stands on."""
        return height(self.setting, self.writing) + 2 * around(
            self.writing, max(self.setting.sizes))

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
        writing = self.writing
        words = [word for row in self.setting.rows for word in row]
        counts = _counts(words) if writing.counts else None
        if self.kind == "title" and counts is not None and not _number(words[counts]):
            # Nobody chose a word of the title: only a number is sure to be the one.
            counts = None
        for n in range(len(words)):
            there, mark = not self.said or n < said, None
            if n in self.hits:
                mark = writing.hits
            elif said and self.said[n] == self.said[said - 1] and writing.said:
                mark = writing.said
            elif n == counts:
                mark = writing.counts
            # A word that hits is not seen before it is said.
            seen = 1.0 if there else 0.0 if n in self.hits else writing.waiting
            yield Shown(self.colours(mark.colour if mark else writing.colour), seen,
                        1 + mark.grows if mark else 1.0, mark.plate if mark else None)


def _counts(words: Sequence[str]) -> int:
    """The word that counts in a sentence: a number, or else the longest, what comes before an
    apostrophe left aside. The last one when several are as long."""
    def weight(n: int) -> tuple[bool, int, int]:
        return (_number(words[n]),
                sum(map(str.isalnum, words[n].rpartition("\u2019")[2])), n)

    return max(range(len(words)), key=weight)


def _number(word: str) -> bool:
    return any(map(str.isdigit, word))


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
            low = self._edge(frame, (HEIGHT + self.bars.seam) // 2, HEIGHT / 2)
            return ((HEIGHT - low, low),)
        return (0, self._edge(frame, self.bars.lid, 0)), (self.bars.foot, HEIGHT)

    def _edge(self, frame: int, rest: int, above: float) -> int:
        """The lower edge of a bar: as low as what is written on it, then back to its place,
        slower and slower."""
        edge = rest
        for text in self.texts:
            down = round(text.y + text.height / 2) + self.bars.pad
            if above <= text.y < above + OVERHEAD and down > rest and text.first <= frame:
                left = 1 - max(0, frame - text.last + 1) / _CLOSES
                edge = max(edge, rest + round((down - rest) * max(0.0, left) ** 3))
        return edge

    def paint(self, canvas: Image.Image, phase: Hashable) -> None:
        for top, bottom in phase:  # type: ignore[attr-defined]
            canvas.paste((0, 0, 0, 255), (0, top, WIDTH, bottom))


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
        writing = replace(writing, size=writing.size or band.size)
        bare = band.bare and writing.strip is not None
        rows = band.text.strip().split("\n")
        if places:
            # A sentence is cut where it suits its letters. Two sentences stay apart.
            rows = re.sub(r"\n(?![A-Z\u00c0-\u00dd«])", " ", band.text.strip()).split("\n")
        text = Text("title", band.first, band.last, tuple(spelled(row, writing) for row in rows),
                    writing, self.colours, self.timeline.fps, 0,
                    _OVER_THE_EYES if places else math.inf)
        if places and _stacked(self.timeline, band.first):
            y = HEIGHT / 2
        else:
            top = places.title if places else min(band.y, HEIGHT - text.height)
            y = top + text.height / 2
        # A bare title stands where it would on its strip.
        return replace(text, y=y, writing=replace(writing, strip=None, shadow=UNDER) if bare
                       else writing)

    def captions(self) -> list[Text]:
        captions, look = self.timeline.captions, self.look
        screens: list[Sequence[Caption]] = [[caption] for caption in captions]
        if look.together:
            run_on = [caption for caption in captions if caption.style == "word" or (
                caption.style == "big" and look.captions.hits and not _overhead(caption))]
            screens = [[caption] for caption in captions if caption not in run_on]
            for sentence in _sentences(run_on):
                screens += self._cut(sentence, look.together)
            screens.sort(key=lambda screen: screen[0].first)
        texts = [self._screen(screen) for screen in screens]
        return self._clear(texts) if look.places else texts

    def _clear(self, texts: Sequence[Text]) -> list[Text]:
        """Two texts are never at the same place. The words give way to the next ones, and a
        note goes under what the clip counts."""
        starts = [text.first for text in texts if text.kind == "caption"]
        out = []
        for text in texts:
            if text.kind == "caption":
                text = replace(text, last=min(
                    [text.last, *(first for first in starts if first > text.first)]))
            for one in texts if text.kind == "note" else ():
                down = one.y + (one.height + text.height) / 2 + _GAP
                if (one.kind == "counter" and one.first < text.last and text.first < one.last
                        and text.y < down < OVERHEAD):
                    text = replace(text, y=down)
            out.append(text)
        return out

    def _screen(self, captions: Sequence[Caption]) -> Text:
        """What captions that are shown together become."""
        look, one, places = self.look, captions[0], self.look.places
        writing = look.captions
        if all(caption.style == "big" for caption in captions):
            writing = look.big
        elif one.style == "direction":
            writing = look.note
        writing = replace(writing, size=writing.size or round(one.size * _LINE_TO_LETTERS))
        if not all(caption.words for caption in captions):
            # Nobody knows which word is being said: none is lit.
            writing = replace(writing, said=None)
        kind, y, tall = "caption", float(one.y), math.inf
        if places:
            tall = _UNDER_THE_CHIN
            if _overhead(one):
                kind = "counter"
            elif _stacked(self.timeline, one.first):
                rows = writing.strip.rows if writing.strip else 0
                tall = max(_BETWEEN_FACES, rows * writing.leading * writing.size)
            elif one.style == "direction":
                kind, y = "note", places.note
            else:
                y = places.captions
        words = [(first, word, caption.style == "big") for caption in captions
                 for first, text in _said(caption, writing) for word in spelled(text, writing)]
        hits = frozenset(n for n, word in enumerate(words) if word[2] and writing.hits)
        shows = writing.said or writing.waiting < 1 or hits
        return Text(kind, one.first, captions[-1].last, (tuple(word for _, word, _ in words),),
                    writing, self.colours, self.timeline.fps, y, tall,
                    tuple(first for first, _, _ in words) if shows else (), hits)

    def _cut(self, sentence: Sequence[Caption], together: int) -> list[Sequence[Caption]]:
        """The captions of a sentence over as few screens as they fit on, each about as long as
        the others: no word is left alone at the end."""
        if together == 1:
            return [*_one_by_one(sentence, round(_SHORTEST * self.timeline.fps))]
        for count in range(1, len(sentence) + 1):
            lengths = [len(row) for row in balanced(
                [caption.text for caption in sentence], count, self.look.captions.face, even=True)]
            ends = [sum(lengths[:n]) for n in range(len(lengths) + 1)]
            screens = [sentence[a:b] for a, b in pairwise(ends)]
            texts = [self._screen(screen) for screen in screens]
            if all(len(text.lines[0]) <= together
                   and min(text.setting.sizes) == text.writing.size for text in texts):
                break
        return screens

    def card(self, card: Card) -> Text:
        writing = replace(self.look.card, waiting=0.0)
        if card.on == "black":
            writing = replace(writing, shadow=None)
        # A word lands as one, even a number with a space in it.
        words = [(word.first, " ".join(spelled(word.text, writing)).replace(" ", TOGETHER))
                 for word in card.words]
        return Text("card", card.first, card.last, (tuple(word for _, word in words),), writing,
                    self.colours, self.timeline.fps, HEIGHT / 2, _ALONE,
                    tuple(first for first, _ in words))


# Between a note and what the clip counts.
_GAP = 24
# When words are shown one by one, none is seen for less than so many seconds.
_SHORTEST = 0.2


def _stacked(timeline: Timeline, frame: int) -> bool:
    return any(picture.first <= frame < picture.last and len(picture.views) == 2
               for picture in timeline.pictures)


def _overhead(caption: Caption) -> bool:
    """What the clip counts is written over the face, for as long as it is true."""
    return caption.style == "big" and caption.y < OVERHEAD


def _said(caption: Caption, writing: Writing) -> list[tuple[int, str]]:
    """What a caption says, each part on the frame it is said."""
    if caption.words and writing.case:
        return [(word.first, word.text) for word in caption.words]
    return [(caption.first, caption.text)]


def _sentences(captions: Sequence[Caption]) -> Iterator[list[Caption]]:
    """The captions that run on. A silence, a full stop or another place ends them."""
    sentence: list[Caption] = []
    for caption in captions:
        if sentence:
            before = sentence[-1]
            if (caption.first > before.last or caption.y != before.y
                    or (before.words and before.words[-1].text[-1] in ".?!…")):
                yield sentence
                sentence = []
        sentence.append(caption)
    if sentence:
        yield sentence


def _one_by_one(sentence: Sequence[Caption], shortest: int) -> list[list[Caption]]:
    """One strong word at a time, with the small ones that lead to it. None goes by too fast to
    be read."""
    words = [one for caption in sentence for one in _apart(caption)]
    groups: list[list[Caption]] = [[]]
    for word in words:
        groups[-1].append(word)
        strong = sum(map(str.isalnum, word.text)) > 3 or _number(word.text)
        if strong and word.last - groups[-1][0].first >= shortest:
            groups.append([])
    left = groups.pop()
    if left and groups and left[-1].last - left[0].first < shortest:
        groups[-1] += left
    elif left:
        groups.append(left)
    return groups


def _apart(caption: Caption) -> list[Caption]:
    """A caption for each of its words, when the time of each is known."""
    ends = [*(word.first for word in caption.words[1:]), caption.last]
    return [replace(caption, first=word.first, last=end, text=word.text, words=(word,))
            for word, end in zip(caption.words, ends, strict=True)] if caption.words else [caption]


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


def text_layer(
    timeline: Timeline, folder: str, stopped: Callable[[], bool] = lambda: False,
) -> list[tuple[str, int]]:
    """Draws every state of the texts. Returns the files in order, with their frames. ``stopped``
    is asked before each of them: a thread cannot be interrupted."""
    things, shown = written(timeline), []
    files: dict[tuple, str] = {}
    for state, frames in groupby(
            range(timeline.frames), lambda frame: state_of(things, timeline, frame)):
        if stopped():
            break
        if state not in files:
            files[state] = os.path.join(folder, f"text-{len(files):04d}.png")
            draw(things, state).save(files[state], compress_level=1)
        shown.append((files[state], sum(1 for _ in frames)))
    return shown
