"""Everything written on the clip, as one see-through picture per state.

What is written changes a few times a second, not at every frame. Each state is drawn once,
and shown from its first frame to its last: a word lands on the frame of its first sound.
"""

from __future__ import annotations

import math
import os
import re
from collections.abc import Callable, Hashable, Iterable, Iterator, Sequence
from dataclasses import dataclass, replace
from functools import cached_property, lru_cache
from itertools import chain, groupby, pairwise
from statistics import fmean, mode
from typing import ClassVar, Literal, Protocol, TypeVar

from PIL import Image, ImageChops, ImageDraw, ImageFilter

from .blocks import TOGETHER, Setting, height, leads, paint, pause, set_in, spelled, strain
from .lettering import EDGED, UNDER, WHITE, balanced, fitted, line, width
from .looks import DEFAULT, LOOKS, Arrival, Palette, Writing, palette
from .pictures import GROUND, GROUND_EVERY, WIDE, Source, faces_on
from .timeline import HEIGHT, WIDTH, Band, Caption, Card, Message, Picture, Timeline

# TikTok, Reels and Shorts lay their buttons over the right edge, in the lower half.
_BUTTONS_TOP, _BUTTONS_BOTTOM, _BUTTONS_LEFT = 880, 1640, 940
_LIMIT, _LIMIT_BESIDE_BUTTONS, _LIMIT_OF_TITLES = 960, 800, 1000
# Lower, they write the name and the title of the clip.
_LOWEST = 1520

# Caption sizes count the height of the line, as subtitle files do: ascent and descent of the
# face, 1.366 times the size of its letters.
_LINE_TO_LETTERS = 1 / 1.366

# How a text lands: seconds, then the share of its size, or of its marker.
_ARRIVES: dict[Arrival, tuple[tuple[float, float], ...]] = {
    "pop": ((0.0, 0.88), (0.08, 1.06), (0.16, 1.0)),
    "slam": ((0.0, 1.35), (0.08, 0.96), (0.14, 1.0)),
    "stroke": ((0.0, 0.3), (0.12, 1.0)),
}


class Written(Protocol):
    """Something written for a while. ``phase`` names what it looks like on a frame."""

    kind: str
    first: int
    last: int

    def phase(self, frame: int) -> Hashable: ...

    def paint(self, canvas: Image.Image, phase: Hashable) -> None: ...


# What a text is, by the name of its writing in a look.
Kind = Literal["title", "caption", "hit", "count", "note", "card"]
_SPOKEN = ("caption", "hit")


@dataclass(frozen=True)
class Text:
    """Words around one height: all there from the start, or each when it is said."""

    kind: Kind
    first: int
    last: int
    lines: tuple[str, ...]
    writing: Writing
    size: int                 # of its letters, the largest allowed
    colours: Palette
    fps: int
    y: float = 0.0            # its middle
    tall: float = math.inf    # how much room it has from top to bottom
    said: tuple[int, ...] = ()    # the frame each word is said on, for a writing that shows it
    moved: bool = False       # it was on the picture before, somewhere else
    narrow: bool = False      # its last row is beside the buttons, if its middle is not
    least: int = 0            # its letters are no smaller, when one more row is enough for that

    @cached_property
    def setting(self) -> Setting:
        return set_in(
            self.lines, self.writing, self.size, self.room, self.tall, self.least)

    @property
    def room(self) -> int:
        """How long a row may be without going under the buttons. Without a look, a title is as
        long as its timeline asks."""
        if self.writing.left is not None:
            return _BUTTONS_LEFT - self.writing.left
        beside = _BUTTONS_TOP <= self.y <= _BUTTONS_BOTTOM
        if self.narrow or (beside and (self.kind != "title" or self.writing.spelling)):
            return _LIMIT_BESIDE_BUTTONS
        return _LIMIT_OF_TITLES if self.kind == "title" else _LIMIT

    @property
    def height(self) -> float:
        return height(self.setting, self.writing)

    @property
    def foot(self) -> float:
        """Where its last row ends, without what it stands on."""
        return self.y + len(self.setting.rows) * self.setting.size * self.writing.leading / 2

    def phase(self, frame: int) -> Hashable:
        """How far it is from its place, the words that are there, and the one that is marked."""
        said = sum(first <= frame for first in self.said)
        return self._landed(frame), said if self.kind == "card" else None, self._marked(said)

    def _landed(self, frame: int) -> float:
        """How far a text is from its place, or its marker from its end: 1 once it is there."""
        if self.writing.arrives and not self.moved:
            seconds = (frame - self.first) / self.fps
            for (a, small), (b, large) in pairwise(_ARRIVES[self.writing.arrives]):
                if seconds < b:
                    return round(small + (large - small) * (seconds - a) / (b - a), 3)
        return 1.0

    def paint(self, canvas: Image.Image, phase: Hashable) -> None:
        share, words, marked = phase  # type: ignore[misc]
        drawn = self.writing.arrives == "stroke"
        setting = self.setting if drawn else replace(
            self.setting, size=max(1, round(self.setting.size * share)))
        paint(canvas, setting, self.writing, self.colours, self.y,
              words=words, marked=marked, stroke=share if drawn else 1.0)

    def _marked(self, said: int) -> int | None:
        """The word under the marker: the last one said that means something. In a title or on a
        card, the largest number written so far takes it and keeps it."""
        words = [word for row in self.setting.rows for word in row.split(" ")]
        digits = [sum(map(str.isdigit, word)) for word in words[:said if self.said else None]]
        if self.kind in ("title", "card") and max(digits, default=0) > 1:
            return max(range(len(digits)), key=lambda n: (digits[n], n))
        return max((n for n in range(said) if not leads(words[n])), default=None)


# --- what a timeline says, as its look writes it ------------------------------------------

_Shown = TypeVar("_Shown", Text, Caption, Picture)
Span = tuple[float, float]    # from one height of the screen to another
# What the pictures show on a frame of the clip, small and grey, when somebody has looked.
Ground = Callable[[int], Image.Image | None]

# Higher than this, a caption is over the face: that is where a clip counts.
_OVERHEAD = 640
# Under the tabs of the applications, where one picture ends on another, and what is left between
# two texts.
_TOP, _SEAM, _GAP = 256, 960, 24
# How tall a text may be: from the hair to the eyes or from the chin to what the applications
# write under the clip, between two faces one above the other, next to another text that is there
# already, over a note, and alone on the screen.
_BESIDE_A_FACE, _BETWEEN_FACES, _BY_ANOTHER, _OVER_A_NOTE, _ALONE = 290, 226, 160, 140, 900
# An eyebrow under the very edge of a text is no face covered. And how small its letters may be to
# stay off a face: smaller, a title is no title any more.
_GRAZES, _LEAST = 12, {"title": 44, "count": 60}
# White words are lost over what is printed: letters on a jumper, a screen full of figures, the
# stripes of a scarf. There, a point of a small copy is often an edge, this much lighter or darker
# (out of 255) than its neighbour. In a place at least so many pixels wide, 4 points in 100 at most
# are one in clips that were all read, over a zip, a microphone or folds. On print, 6 and more.
_AN_EDGE, _PLACE, _PRINTED = 60, 480, 0.05
# Nobody sees a shorter silence, nobody reads a shorter text, and a shorter one than that only
# flickers. Then what it takes to say a word, and to read a title. In seconds.
_SILENCE, _READ_IN, _BLINK, _SAID, _TITLE_READ = 0.3, 0.4, 0.12, 0.2, 2.4
# What it costs to cut a sentence in screens: one more of them, one too fast to be read, and a cut
# where the sentence does not breathe, from a screen to the next or from a row to the next.
_ONE_MORE, _TOO_FAST, _CUT_SHORT = 1.26, 3.0, 1.6


class _Writer:
    """What is said is written under the chin, and a note under it, where the timeline says. A
    look that cuts the sentences its own way has its own place for a title and for a count, and
    for everything over two faces. Wherever that is, neither is written on a face."""

    def __init__(
        self, timeline: Timeline, source: Source = WIDE, ground: Ground = lambda frame: None,
    ) -> None:
        self.timeline, self.look = timeline, LOOKS[timeline.look or DEFAULT]
        self.source, self.ground = source, ground
        self.faces: dict[int, list[tuple[float, float, float]]] = {}  # of the frames asked so far
        self.dressed = self.look.together > 0
        self.colours = palette(timeline.accent or self.look.accent)
        self.timed = any(caption.words for caption in timeline.captions)
        runs = [(two, [*run]) for two, run in groupby(
            timeline.pictures, lambda picture: len(picture.views) == 2)]
        self.pairs = [(run[0].first, run[-1].last) for two, run in runs if two]

    def texts(self) -> list[Text]:
        """From the bottom to the top."""
        if not self.dressed:
            said = [self._screen([caption]) for caption in self.timeline.captions]
            return self._set_apart(
                [*(self._bared(self._title(band), said) for band in self.timeline.bands), *said])
        said = self._in_turn([self._screen(screen) for sentence in self._sentences()
                              for screen in self._cut(sentence)])
        return self._set_apart(
            [*self.added, *map(self._in_place, chain(*map(self._by_picture, said)))])

    @cached_property
    def captions(self) -> list[Caption]:
        """In order, and whole: the timeline writes twice, at two heights, what a cut moves."""
        whole: list[Caption] = []
        for caption in sorted(self.timeline.captions, key=lambda caption: caption.first):
            for n, one in enumerate(whole):
                if ((one.last, one.text, one.style) == (caption.first, caption.text, caption.style)
                        and one.y != caption.y):
                    # Each half has all the words, those of the other pushed to its edge.
                    words = tuple(after if after.first > caption.first else before
                                  for before, after in zip(one.words, caption.words, strict=False))
                    whole[n] = replace(caption, first=one.first, words=words)
                    break
            else:
                whole.append(caption)
        return whole

    @cached_property
    def spoken(self) -> list[Caption]:
        """What is said, a word at a time when the timeline says when. A comma alone is none."""
        return [self._on_a_cut(word) for caption in self.captions
                if self._kind(caption) in _SPOKEN
                for word in self._words(caption) if word.text.strip(" .,;:…")]

    @cached_property
    def added(self) -> list[Text]:
        """What the clip adds, each clear of those before it. What it counts keeps its place,
        whatever is written under it, and leaves with the last word: a clip may end on somebody
        who says nothing."""
        ends = max((one.last for one in (*self.spoken, *self.timeline.cards,
                                         *self.timeline.messages)), default=self.timeline.frames)
        counts = [self._screen([caption]) for caption in self.captions
                  if self._kind(caption) == "count"]
        counts = [replace(text, last=ends) if text.first < ends < text.last else text
                  for text in counts]
        notes = [self._screen([caption]) for caption in self.timeline.captions
                 if self._kind(caption) == "note"]
        titles = [*map(self._title, self.timeline.bands)]
        placed = self._placed([*titles, *counts, *notes])
        if counts and self._on_faces(placed):
            # A long title under a chin leaves no place there for what is counted.
            smaller = [replace(title, tall=_BY_ANOTHER) for title in titles]
            placed = min(placed, self._placed([*smaller, *counts, *notes]), key=self._on_faces)
        return placed

    def _placed(self, texts: Iterable[Text]) -> list[Text]:
        placed: list[Text] = []
        for text in chain(*map(self._by_picture, map(self._on_a_cut, texts))):
            placed.append(self._bared(self._clear_of(_during(text, placed), text), placed))
        return placed

    def _on_faces(self, texts: Iterable[Text]) -> int:
        """On how many frames what the clip adds is on a face. Eyes and mouths count twice."""
        return sum(self._covers(text, chins=chins)
                   for text in texts if text.kind in _LEAST for chins in (True, False))

    def card(self, card: Card) -> Text:
        writing = self.look.card
        if card.on == "black":
            writing = replace(writing, shadow=None)
        # A word lands as one, even a number with a space in it.
        words = [spelled(word.text, writing.spelling).replace(" ", TOGETHER) for word in card.words]
        return Text("card", card.first, card.last, (" ".join(words),), writing,
                    writing.size or 0, self.colours, self.timeline.fps, HEIGHT / 2, _ALONE,
                    tuple(word.first for word in card.words))

    def _title(self, band: Band) -> Text:
        writing = self.look.title
        text = Text("title", band.first, band.last,
                    tuple(spelled(row, writing.spelling) for row in _rows(band.text, writing)),
                    writing, writing.size or band.size, self.colours, self.timeline.fps)
        text = replace(text, y=min(band.y, HEIGHT - text.height) + text.height / 2)
        if band.bare and writing.strip and not self.dressed:
            # A bare title stands where it would on its strip.
            text = replace(text, writing=replace(
                writing, shadow=UNDER, strip=replace(writing.strip, shade=0)))
        return text

    def _screen(self, captions: Sequence[Caption]) -> Text:
        """What captions that are read together become."""
        one, kind = captions[0], self._kind(captions[0])
        writing: Writing = getattr(self.look, kind)
        words = [(caption.first, word) for caption in captions
                 for word in spelled(caption.text, writing.spelling).split(" ")]
        timed = writing.marker and all(caption.words for caption in captions)
        text = Text(kind, one.first, captions[-1].last, (" ".join(word for _, word in words),),
                    writing, writing.size or round(one.size * _LINE_TO_LETTERS), self.colours,
                    self.timeline.fps, one.y, said=tuple(first for first, _ in words) if timed
                    else ())
        return self._in_place(text) if self.dressed and kind in _SPOKEN else text

    def _kind(self, caption: Caption) -> Kind:
        """What is said, where it is said, or what the clip adds: what it counts, for as long as
        it is true, and a word between two stars."""
        if caption.style == "big":
            counts = caption.y < _OVERHEAD or (self.timed and not caption.words)
            return "count" if counts else "hit"
        return "note" if caption.style == "direction" else "caption"

    def _pair(self, frame: int) -> tuple[int, int] | None:
        """From when to when there is a face above another."""
        return next((pair for pair in self.pairs if pair[0] <= frame < pair[1]), None)

    @cached_property
    def under_a_chin(self) -> float:
        """Where the timeline writes what is said over one face, most of the time."""
        heights = [caption.y for caption in self.timeline.captions
                   if self._kind(caption) in _SPOKEN and not self._pair(caption.first)]
        return mode(heights) if heights else _LOWEST - _BESIDE_A_FACE / 2

    def _in_place(self, text: Text) -> Text:
        """What is said goes under the chin, or between two faces. It keeps to one row while there
        is a note under it."""
        others = _during(text, self.added)
        if self._pair(text.first):
            return self._between(others, text)
        writing: Writing = getattr(self.look, text.kind)
        tall, lowest = _BESIDE_A_FACE, float(_LOWEST)
        for note in (one for one in others if one.kind == "note"):
            tall, lowest = _OVER_A_NOTE, note.y - note.height / 2 - _GAP
            writing = _within(writing, tall)
        text = replace(text, y=self.under_a_chin, tall=tall, writing=writing)
        # Taller than one row, it grows away from the face.
        more = text.height - text.setting.size * writing.leading
        return replace(text, y=min(text.y + more / 2, lowest - text.height / 2))

    def _clear_of(self, others: Sequence[Text], text: Text) -> Text:
        """What the clip adds goes over the face, under what is there, or between two faces. A
        note is where the timeline says, under the words."""
        if self._pair(text.first):
            return self._between(others, text)
        if text.kind == "note":
            return text
        text = replace(text, y=_TOP, tall=min(text.tall, _BESIDE_A_FACE))
        top = float(_TOP)
        for one in sorted(others, key=_box):
            if _box(one)[0] < top + text.height + _GAP:
                top = _box(one)[1] + _apart(one, text)
        return replace(text, y=top + text.height / 2)

    def _bared(self, text: Text, others: Iterable[Text]) -> Text:
        """What the clip adds, off the faces, in one place from its first frame to its last. When
        nothing is free for so long, a title leaves with the last picture that has a place for it,
        if there was time to read it. If not, better a chin covered than a mouth, and a mouth than
        for longer. A note is under the words, where no face is."""
        if text.kind not in _LEAST:
            return text
        under = [picture for picture in self.timeline.pictures
                 if picture.first < text.last and text.first < picture.last]
        ends = [text.last]
        if text.kind == "title":
            soonest = text.first + self._frames(_TITLE_READ)
            ends += [cut.last for cut in reversed(under) if soonest <= cut.last < text.last]
        for end in ends:
            if one := self._free(replace(text, last=end), others):
                return one
        places = [self._free(text, others, chins=False)]
        places += [self._free(replace(text, first=max(text.first, picture.first),
                                      last=min(text.last, picture.last)), others)
                   for picture in under]
        return min((replace(one, first=text.first, last=text.last) for one in places if one),
                   key=lambda one: self._covers(one, chins=False), default=text)

    def _free(self, text: Text, others: Iterable[Text], *, chins: bool = True) -> Text | None:
        """The text where it is, when that is on no face for as long as it lasts. Otherwise in the
        nearest place that is free, under the tabs of the applications and beside the ``others``,
        its letters a little smaller if that is what it takes. None when nothing is."""
        if not self._covers(text, chins=chins):
            return text
        # A look that cuts the sentences writes them after it: they keep their place.
        said = _LOWEST - _BESIDE_A_FACE if self.dressed else _LOWEST + _GAP
        faces = chain(*(self._faces(frame, chins) for frame in range(text.first, text.last)))
        taken = _joined([(0, _TOP - _GAP), *faces, *map(_box, _during(text, others)),
                         (said, HEIGHT)])
        found = []
        for (_, above), (below, _) in pairwise(taken):
            high, low = above + _GAP, below - _GAP
            if low <= high:
                continue
            one = replace(text, tall=min(text.tall, low - high), least=_LEAST[text.kind])
            for _ in range(2):  # lower, the buttons may leave it less room, for more rows
                top = min(max(_box(text)[0], high), low - one.height)
                one = replace(one, y=top + one.height / 2)
                one = replace(one, narrow=one.foot > _BUTTONS_TOP)
            if one.setting.size >= _LEAST[text.kind] and one.height <= low - high + 1:
                found.append(one)
        return min(found, key=lambda one: abs(_box(one)[0] - _box(text)[0]), default=None)

    def _covers(self, text: Text, *, chins: bool) -> int:
        """On how many frames a text is on a face."""
        top, bottom = _box(text)
        return sum(any(min(bottom, low) - max(top, high) > _GRAZES
                       for high, low in self._faces(frame, chins))
                   for frame in range(text.first, text.last))

    def _faces(self, frame: int, chins: bool) -> list[Span]:
        """The faces of a frame, from their eyebrows down to their chin, or to their mouth."""
        if frame not in self.faces:
            picture = next(one for one in self.timeline.pictures if one.first <= frame < one.last)
            self.faces[frame] = [] if self.timeline.covered(frame) else faces_on(
                self.source, picture, frame, self.timeline.fps)
        return [(brows, chin if chins else mouth) for brows, mouth, chin in self.faces[frame]]

    def _set_apart(self, texts: Sequence[Text]) -> list[Text]:
        """Over something printed, letters that stand on nothing get a thin black edge. What is
        said is written the same way for as long as a picture lasts, and nothing moves."""
        def bare(text: Text) -> bool:
            strip, plate = text.writing.strip, text.writing.plate
            return bool(text.writing.shadow and not plate and not (strip and strip.shade))

        def over(text: Text) -> list[tuple[Kind, Picture]]:
            kind: Kind = "caption" if text.kind in _SPOKEN else text.kind
            return [(kind, picture) for picture in _during(text, self.timeline.pictures)]

        printed = [(kind, picture) for text in filter(bare, texts)
                   for kind, picture in over(text) if self._on_print(text, picture)]
        return [replace(text, writing=replace(text.writing, shadow=EDGED))
                if bare(text) and any(place in printed for place in over(text)) else text
                for text in texts]

    def _on_print(self, text: Text, picture: Picture) -> bool:
        """Whether a picture has something printed under a text, or right beside it."""
        size, writing = text.setting.size, text.writing
        long = max(width(row, writing.face, size, writing.tracking) for row in text.setting.rows)
        half, (top, bottom) = max(long + size, _PLACE) / 2, _box(text)
        left, top, right, bottom = (round(at * GROUND[0] / WIDTH) for at in (
            WIDTH / 2 - half, top, WIDTH / 2 + half, bottom))
        place = max(1, left), max(1, top), min(GROUND[0], right), min(GROUND[1], bottom)
        frames = range(max(text.first, picture.first), min(text.last, picture.last), GROUND_EVERY)
        found = [_edges(ground, place) for frame in frames if (ground := self.ground(frame))]
        return bool(found) and fmean(found) >= _PRINTED

    def _between(self, others: Sequence[Text], text: Text) -> Text:
        """Between two faces, the first text is where the pictures meet, and the next above it. A
        note goes under them, on the hair of the second face: the words do not move for it."""
        writing: Writing = getattr(self.look, text.kind)
        if text.kind == "note":
            under = max((one.y + one.height / 2 for one in others),
                        default=_SEAM + _OVER_A_NOTE / 2)
            return replace(text, y=under + _GAP + text.height / 2)
        tall = _OVER_A_NOTE if any(one.kind == "note" for one in others) else _BETWEEN_FACES
        others = [one for one in others if one.kind != "note"]
        if not others:
            writing = replace(writing, strip=writing.strip or self.look.seam)
            return replace(text, y=_SEAM, tall=tall, writing=_within(writing, tall))
        text = replace(text, y=_TOP, tall=_BY_ANOTHER, writing=_within(writing, _BY_ANOTHER))
        bottom = min(one.y - one.height / 2 - _apart(one, text) for one in others)
        return replace(text, y=bottom - text.height / 2)

    def _cuts(self, text: Text | Caption) -> list[int]:
        """When there is one face more, or less, behind a text."""
        return [edge for pair in self.pairs for edge in pair if text.first < edge < text.last]

    def _on_a_cut(self, text: _Shown) -> _Shown:
        """What would be there for a blink before a cut lands with the picture."""
        cut = min(self._cuts(text), default=math.inf)
        return replace(text, first=cut) if cut - text.first <= self._frames(_BLINK) else text

    def _by_picture(self, text: Text) -> Iterator[Text]:
        """A text over one face and then over two does not have the same place on both. What is
        left of it on the second picture is not shown when it is too short to be read."""
        for first, last in pairwise([text.first, *self._cuts(text), text.last]):
            moved = first > text.first
            if not moved or last - first >= self._frames(_READ_IN):
                yield replace(text, first=first, last=last, moved=moved)

    def _words(self, caption: Caption) -> list[Caption]:
        """A caption for each of its words, when it says when: two on the same frame are one. But
        none for what a card or a bubble is about to say: written early, it would give away what
        they are there to reveal."""
        words = [caption]
        if caption.words and caption.style == "word":
            said = [(first, tuple(run)) for first, run in groupby(
                caption.words, lambda word: word.first)]
            words = [replace(caption, first=first, last=end, words=run,
                             text=" ".join(word.text for word in run))
                     for (first, run), end in zip(
                         said, [*(first for first, _ in said[1:]), caption.last], strict=True)]
        return [word for word in words if not any(
            one.first <= word.first < one.last and (word.words or word.last <= one.last)
            for one in (*self.timeline.cards, *self.timeline.messages))]

    def _sentences(self) -> Iterator[list[Caption]]:
        """The captions that run on. A silence, the end of a sentence, a word that hits, or one
        face more or less on the screen, ends them."""
        sentence: list[Caption] = []
        for caption in self.spoken:
            if sentence:
                before, end = sentence[-1], sentence[-1].text[-1]
                if (end in ".?!…" or (end in ",;:" and caption.text[:1].isupper())
                        or "big" in (caption.style, before.style)
                        or caption.first - before.last >= self._frames(_SILENCE)
                        or self._pair(caption.first) != self._pair(before.first)):
                    yield sentence
                    sentence = []
            sentence.append(caption)
        if sentence:
            yield sentence

    def _cut(self, sentence: Sequence[Caption]) -> list[Sequence[Caption]]:
        """A sentence over the screens that are the easiest to read: as many words as the look
        wants, long enough to be read, and cut where the sentence breathes. The best way to cut
        what comes before each word is kept, so every way to cut is weighed."""
        starts = [*(word.first for word in sentence), sentence[-1].last]
        words = [word.text for word in sentence]

        def torn(n: int) -> float:
            """How bad it is to cut after ``n`` words. Where the sentence can stop, the voice says
            whether it does: the longer until the next word, the longer the silence. Where it
            cannot, a silence is somebody who looks for their words."""
            bad = pause(" ".join(words[:n]), " ".join(words[n:n + 1]))
            said = _SAID * len(words[n - 1].split(" "))
            silence = max(0.0, (starts[n] - starts[n - 1]) / self.timeline.fps - said)
            return bad if bad > 0 else bad - silence / _SILENCE

        pauses = [0.0, *map(torn, range(1, len(words) + 1))]
        best: list[tuple[float, int]] = [(0.0, 0)]
        for end in range(1, len(sentence) + 1):
            ways = []
            for start in reversed(range(end)):
                text = self._screen(sentence[start:end])
                if start < end - 1 and text.setting.size * text.writing.squeeze < text.size:
                    break
                full = len(text.lines[0].split(" ")) / self.look.together
                hurry = max(0.0, 1 - (starts[end] - starts[start]) / self._frames(_READ_IN))
                ways.append((best[start][0] + _ONE_MORE + (1 - full) ** 2 + _TOO_FAST * hurry
                             + _CUT_SHORT * (pauses[end] + strain(text.setting.rows)), start))
            best.append(min(ways))
        screens, end = [], len(sentence)
        while end:
            screens.append(sentence[best[end][1]:end])
            end = best[end][1]
        return screens[::-1]

    def _in_turn(self, texts: Sequence[Text]) -> list[Text]:
        """One text after the other. A short silence does not make them blink, and each waits for
        the one before to be seen, or to be read when it is a word that hits."""
        turn: list[Text] = []
        for text in texts:
            if turn:
                before, silence = turn[-1], text.first - turn[-1].last
                stays = self._frames(_READ_IN if before.kind == "hit" != text.kind else _BLINK)
                text = self._on_a_cut(replace(text, first=max(
                    text.first, min(before.first + stays, text.last - stays))))
                if silence < self._frames(_SILENCE):
                    turn[-1] = replace(before, last=text.first)
            turn.append(text)
        return turn

    def _frames(self, seconds: float) -> int:
        return round(seconds * self.timeline.fps)


def _rows(text: str, writing: Writing) -> list[str]:
    """The lines of a title. A look cuts a sentence where it suits its own letters: only a quote,
    or what comes after the end of a sentence, starts a line."""
    if writing.spelling is None:
        return text.strip().split("\n")
    return [*filter(str.strip, re.split(r"\n(?=«)|(?<=[.!?…:])\n", text))]


def _within(writing: Writing, tall: int) -> Writing:
    """A strip takes no more than the place there is."""
    strip = writing.strip and replace(writing.strip, tall=min(writing.strip.tall, tall))
    return replace(writing, strip=strip)


def _apart(one: Text, other: Text) -> int:
    """What is left between two texts. Two strips make one: a slit of picture is a mistake."""
    return 0 if one.writing.strip and other.writing.strip else _GAP


def _during(text: Text, others: Iterable[_Shown]) -> list[_Shown]:
    """Those that are on the screen at the same time."""
    return [one for one in others if one.first < text.last and text.first < one.last]


def _box(text: Text) -> Span:
    return text.y - text.height / 2, text.y + text.height / 2


def _edges(ground: Image.Image, place: tuple[int, int, int, int]) -> float:
    """The share of the points of a place that have not the light of the one on their left, or of
    the one above."""
    left, top, right, bottom = place
    here = ground.crop(place)
    apart = ImageChops.lighter(
        ImageChops.difference(here, ground.crop((left - 1, top, right - 1, bottom))),
        ImageChops.difference(here, ground.crop((left, top - 1, right, bottom - 1))))
    return sum(apart.histogram()[_AN_EDGE:]) / (apart.width * apart.height)


def _joined(spans: Iterable[Span]) -> list[Span]:
    """The same heights, in order, those that touch as one."""
    joined: list[Span] = []
    for high, low in sorted(spans):
        if joined and high <= joined[-1][1]:
            high, low = joined[-1][0], max(low, joined.pop()[1])
        joined.append((high, low))
    return joined


# A bubble that is written, then leaves. Written, it is the dark strip people type on their
# stories; sent, it turns white and rises to its place.
_BUBBLE_EDGE, _BUBBLE_WIDE = {"left": 72, "right": 912}, 760
_BUBBLE_PAD, _BUBBLE_ROUND, _BUBBLE_TAIL = (44, 32), 52, 14
_BUBBLE_LETTERS, _BUBBLE_LEADING, _BUBBLE_ROWS = 70, 1.22, 5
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
        top = min(self.message.y - tall // 2, _LOWEST - _RISES - tall) + rest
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


def written(
    timeline: Timeline, source: Source = WIDE, ground: Ground = lambda frame: None,
) -> list[Written]:
    """From the bottom to the top. ``source`` has the pictures, whose faces stay bare, and
    ``ground`` is what they show under the letters."""
    writer = _Writer(timeline, source, ground)
    return [
        *writer.texts(),
        *(WrittenMessage(message) for message in timeline.messages),
        *map(writer.card, timeline.cards),
    ]


def draw(things: Sequence[Written], state: Iterable[tuple[int, Hashable]]) -> Image.Image:
    canvas = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    for n, phase in state:
        things[n].paint(canvas, phase)
    return canvas


def seen(
    things: Sequence[Written], timeline: Timeline, frame: int,
) -> tuple[tuple[int, Hashable], ...]:
    """The things written on a frame, and what each looks like there."""
    there = [(n, thing) for n, thing in enumerate(things) if thing.first <= frame < thing.last]
    if timeline.covered(frame):
        there = [(n, thing) for n, thing in there if thing.kind == "card"]
    elif any(thing.kind == "message" for _, thing in there):
        # The bubble says the words: written twice, they are read once and a half.
        there = [(n, thing) for n, thing in there if thing.kind in ("message", "title")]
    return tuple((n, thing.phase(frame)) for n, thing in there)


def text_layer(
    timeline: Timeline, folder: str, stopped: Callable[[], bool] = lambda: False,
    source: Source = WIDE, ground: Ground = lambda frame: None,
) -> list[tuple[str, int]]:
    """Draws every state of the texts. Returns the files in order, with their frames. ``stopped``
    is asked before each of them: a thread cannot be interrupted."""
    things = written(timeline, source, ground)
    files: dict[tuple, str] = {}
    shown = []
    for state, frames in groupby(
            range(timeline.frames), lambda frame: seen(things, timeline, frame)):
        if stopped():
            break
        if state not in files:
            files[state] = os.path.join(folder, f"text-{len(files):04d}.png")
            draw(things, state).save(files[state], compress_level=1)
        shown.append((files[state], sum(1 for _ in frames)))
    return shown
