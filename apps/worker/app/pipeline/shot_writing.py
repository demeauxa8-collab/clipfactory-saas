"""The writing in the picture, and whether it belongs to the scene.

An editor needs to know two things about it. A mirrored shot shows a logo backwards, so any
writing forbids it. And a sentence somebody already laid over the picture (a title, a
question, the graphics of a television extract) would sit under the captions of the clip,
so that passage is better left alone.

What belongs to the scene comes back all the time with its camera: the name on a jumper, a
poster. What was laid over the picture is there for a moment. A name on a jumper moves with
the person who wears it, and they wear it in front of every camera, even where the words are
too small or too slanted to be read.

Times are in ms, places in shares of the picture.
"""

from __future__ import annotations

import unicodedata
from bisect import bisect_right
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from difflib import SequenceMatcher
from itertools import islice, pairwise
from statistics import median

from .shot_cameras import Sitter, View

WORN, SCENE, LAID = "vêtement", "décor", "incrusté"

Box = tuple[float, float, float, float]  # left, top, right, bottom

# Smaller letters are noise, or nobody would read them on a phone; so are letters a lot
# taller than wide: the mouldings of a door.
_LEAST_LETTERS, _LEAST_TALL, _LEAST_SURE = 2, 0.018, 0.3
_LEAST_WIDE = 0.2  # width of a letter, in heights
# Two readings of the same words: the tool mixes letters up, and a fold hides some.
_ALIKE, _ALIKE_IN_PLACE = 0.7, 0.55
# Captions are new words all the time. Words that come back were read not long before: compared
# with this many spellings, ten minutes of captions, three hours of them take a minute.
_LATELY = 1000
# A few letters read where lasting words are, are what a fold or a hand left of them.
_PIECE, _PIECE_REACH = 6, 0.6
# Words that are there for this share of a camera belong to what it films, once the camera
# was looked at for long enough.
_LASTING, _LEAST_LOOKED_MS = 0.3, 20_000
# How much a place changes when the words move: a jumper does, a wall does not.
_MOVES = 0.006
# What is laid over a picture keeps away from its edges, unless it is a very large word:
# small ones that touch an edge are part of the scene, a book on the table the frame cuts.
_EDGE, _SMALL = 0.02, 0.05
# Words under a face, in widths and heights of it, for this share of the readings, are worn.
_BESIDE, _UNDER, _WORN_SHARE = 1.8, 3.6, 0.7
# Where the words of a jumper are when they could not be read: the chest.
_CHEST_BESIDE, _CHEST_FROM, _CHEST_TO = 1.2, 0.2, 2.2


@dataclass(frozen=True)
class Words:
    """What was read at one place of one picture."""

    text: str
    box: Box

    @property
    def x(self) -> float:
        return (self.box[0] + self.box[2]) / 2

    @property
    def y(self) -> float:
        return (self.box[1] + self.box[3]) / 2


@dataclass(frozen=True)
class Writing:
    """Words seen during one shot."""

    text: str
    kind: str
    box: Box
    start: float
    end: float


@dataclass
class _Family:
    """The same words, wherever they were read."""

    seen: list[tuple[int, float, Words]]  # which view, when, what
    kind: str = LAID
    wearer: int = -1

    @property
    def text(self) -> str:
        return Counter(words.text for _, _, words in self.seen).most_common(1)[0][0]


def words_of(rows: Iterable[dict], aspect: float) -> list[Words]:
    """The lines the tool read in one picture, those of one sentence put together.
    ``aspect``: the width of the picture over its height."""
    lines = []
    for row in rows:
        left, top, wide, tall = map(float, row["box"])
        text = " ".join(str(row["string"]).split())
        letters = len(_letters(text))
        if letters >= _LEAST_LETTERS and tall >= _LEAST_TALL \
                and wide * aspect >= _LEAST_WIDE * tall * letters \
                and float(row.get("confidence", 1.0)) >= _LEAST_SURE:
            lines.append(Words(text, (left, top, left + wide, top + tall)))
    lines.sort(key=lambda line: (line.box[1], line.box[0]))
    out: list[Words] = []
    for line in lines:
        for index, block in enumerate(out):
            if _follows(block.box, line.box):
                out[index] = Words(f"{block.text} {line.text}", _around([block.box, line.box]))
                break
        else:
            out.append(line)
    return out


def _follows(block: Box, line: Box) -> bool:
    """Is this line the next one of the block?"""
    tall = line[3] - line[1]
    overlap = min(block[2], line[2]) - max(block[0], line[0])
    return line[1] - block[3] < 0.8 * tall and overlap > 0.3 * min(
        block[2] - block[0], line[2] - line[0])


def _around(boxes: Sequence[Box]) -> Box:
    return (min(box[0] for box in boxes), min(box[1] for box in boxes),
            max(box[2] for box in boxes), max(box[3] for box in boxes))


def _letters(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text.casefold())
    return "".join(letter for letter in plain if letter.isalnum())


def _share(one: Box, other: Box) -> float:
    """How much two boxes cover each other, from 0 to 1."""
    wide = min(one[2], other[2]) - max(one[0], other[0])
    tall = min(one[3], other[3]) - max(one[1], other[1])
    if wide <= 0 or tall <= 0:
        return 0.0
    area = wide * tall
    return area / ((one[2] - one[0]) * (one[3] - one[1])
                   + (other[2] - other[0]) * (other[3] - other[1]) - area)


class _Spelling:
    """One way some words were read."""

    def __init__(self, words: Words, letters: str, family: int) -> None:
        self.words, self.letters, self.family = words, letters, family
        self._match = SequenceMatcher(None, "", letters, autojunk=False)

    def like(self, words: Words, letters: str) -> bool:
        """Are these the same words, read a little otherwise?"""
        if min(len(letters), len(self.letters)) < 3:
            return False
        least = _ALIKE_IN_PLACE if _share(words.box, self.words.box) > 0.3 else _ALIKE
        self._match.set_seq1(letters)
        # The first two are never lower than the real one, and ten times faster.
        return (self._match.real_quick_ratio() >= least and self._match.quick_ratio() >= least
                and self._match.ratio() >= least)


def _families(seen: Sequence[tuple[int, float, Words]]) -> list[_Family]:
    """Readings of the same words together: each one joins the first family it was already read
    in, letter for letter or nearly."""
    families: list[_Family] = []
    known: dict[str, _Spelling] = {}  # by their letters, the last ones that were read at the end
    for row in seen:
        letters = _letters(row[2].text)
        spelling = known.pop(letters, None)
        if spelling is None:
            lately = sorted(islice(reversed(known.values()), _LATELY), key=lambda s: s.family)
            home = next((s.family for s in lately if s.like(row[2], letters)), len(families))
            spelling = _Spelling(row[2], letters, home)
            if home == len(families):
                families.append(_Family([]))
        known[letters] = spelling
        families[spelling.family].seen.append(row)
    return families


def read_writing(
    views: Sequence[View], read: Sequence[tuple[float, Sequence[Words]]],
    person: Callable[[Sitter], int],
) -> dict[int, list[Writing]]:
    """The writing of every view that was looked at, by its place in ``views``.

    ``read``: what every picture that was read says, in order of time, ``[]`` for a picture
    without a word. A view nobody read is not in the answer.
    """
    looked: dict[int, list[tuple[float, Sequence[Words]]]] = defaultdict(list)
    starts = [view.start for view in views]
    for ms, words in read:
        index = bisect_right(starts, ms) - 1
        if index >= 0 and ms < views[index].end:
            looked[index].append((ms, words))
    weights = {index: _weights(views[index], rows) for index, rows in looked.items()}
    families = _families([
        (index, ms, words) for index, rows in looked.items()
        for ms, found in rows for words in found
    ])
    total: Counter[int] = Counter()  # how long each camera was looked at
    for index, rows in weights.items():
        total[views[index].camera] += sum(rows.values())
    for family in families:
        _name_kind(family, views, weights, total, person)
    families = _with_pieces(families, views)
    out: dict[int, list[Writing]] = {index: [] for index in looked}
    for family in families:
        by_view: dict[int, list[tuple[float, Words]]] = defaultdict(list)
        for index, ms, words in family.seen:
            by_view[index].append((ms, words))
        for index, seen in sorted(by_view.items(), key=lambda item: item[0]):
            out[index] += _in_view(family, views[index], seen, [ms for ms, _ in looked[index]])
        if family.kind == WORN:
            for index, view in enumerate(views):
                if view.camera >= 0 and not any(
                    writing.text == family.text for writing in out.get(index, [])
                ) and (chest := _chest(view, family.wearer, person)):
                    out.setdefault(index, []).append(
                        Writing(family.text, WORN, chest, view.start, view.end))
    for rows in out.values():
        rows.sort(key=lambda writing: (writing.start, writing.box[1], writing.box[0]))
    return out


def _weights(view: View, rows: Sequence[tuple[float, Sequence[Words]]]) -> dict[float, float]:
    """The time each picture that was read stands for."""
    times = [ms for ms, _ in rows]
    edges = [view.start, *((a + b) / 2 for a, b in pairwise(times)), view.end]
    return {ms: until - since for ms, (since, until) in zip(times, pairwise(edges), strict=True)}


def _name_kind(
    family: _Family, views: Sequence[View], weights: dict[int, dict[float, float]],
    total: Counter[int], person: Callable[[Sitter], int],
) -> None:
    """Scene, clothes, or laid over the picture."""
    here: Counter[int] = Counter()
    for index, ms in {(index, ms) for index, ms, _ in family.seen}:
        here[views[index].camera] += weights[index][ms]
    lasting = {
        camera for camera, time in here.items()
        if camera >= 0 and total[camera] >= _LEAST_LOOKED_MS and time >= _LASTING * total[camera]
    }
    if not lasting:
        cut = [words.box[3] - words.box[1] < _SMALL and _EDGE > min(
            words.box[0], words.box[1], 1 - words.box[2], 1 - words.box[3])
            for _, _, words in family.seen]
        family.kind = SCENE if 2 * sum(cut) > len(cut) else LAID
        return
    family.kind = SCENE
    seen = [row for row in family.seen if views[row[0]].camera in lasting]
    wearers = Counter(
        wearer for index, ms, words in seen
        if (wearer := _under_whom(views[index], ms, words, person)) >= 0)
    if wearers and _moves(seen, views):
        who, times = wearers.most_common(1)[0]
        if times >= _WORN_SHARE * len(seen):
            family.kind, family.wearer = WORN, who


def _with_pieces(families: Sequence[_Family], views: Sequence[View]) -> list[_Family]:
    """The lasting words, with the pieces of them that were read as something else."""
    lasting = [family for family in families if family.kind != LAID]
    longest, places = [], []  # letters of a piece of each of them, and where they are by camera
    for family in lasting:
        longest.append(min(_PIECE, len(_letters(family.text)) + 2))
        places.append(by_camera := defaultdict(list))
        for index, _, words in family.seen:
            by_camera[views[index].camera].append(words)
    out = list(lasting)
    for family in families:
        if family.kind != LAID:
            continue
        rest = []
        for index, ms, words in family.seen:
            size, camera = len(_letters(words.text)), views[index].camera
            home = next((
                other for other, most, by_camera in zip(lasting, longest, places, strict=True)
                if size <= most and any(_over(words, whole) for whole in by_camera[camera])
            ), None)
            if home is None:
                rest.append((index, ms, words))
            else:
                home.seen.append((index, ms, words))
        if rest:
            out.append(replace(family, seen=rest))
    for family in lasting:
        family.seen.sort(key=lambda row: row[:2])
    return out


def _over(piece: Words, whole: Words) -> bool:
    """Is this piece at the place of these words, and no taller?"""
    wide, tall = whole.box[2] - whole.box[0], whole.box[3] - whole.box[1]
    return (abs(piece.x - whole.x) <= _PIECE_REACH * wide + 0.01
            and abs(piece.y - whole.y) <= _PIECE_REACH * tall + 0.01
            and piece.box[3] - piece.box[1] <= 1.8 * tall)


def _moves(seen: Sequence[tuple[int, float, Words]], views: Sequence[View]) -> bool:
    """Do these words change place in front of the same camera?"""
    by_camera: dict[int, list[Words]] = defaultdict(list)
    for index, _, words in seen:
        by_camera[views[index].camera].append(words)
    words = max(by_camera.values(), key=len)
    if len(words) < 3:
        return False
    x, y = median(w.x for w in words), median(w.y for w in words)
    return max(median(abs(w.x - x) for w in words), median(abs(w.y - y) for w in words)) > _MOVES


def _under_whom(
    view: View, ms: float, words: Words, person: Callable[[Sitter], int],
) -> int:
    """The person whose clothes these words are on, -1 for nobody."""
    best = (_BESIDE, -1)
    for sitter in view.sitters:
        if sitter.seat < 0 or not sitter.faces:
            continue
        near, face = min(sitter.faces, key=lambda row: abs(row[0] - ms))
        aside = abs(words.x - face.center_x) / face.width
        below = (words.y - face.y - face.height) / face.height
        if abs(near - ms) <= 1500 and 0 < below <= _UNDER and aside < best[0]:
            best = aside, person(sitter)
    return best[1]


def _in_view(
    family: _Family, view: View, seen: Sequence[tuple[float, Words]], times: Sequence[float],
) -> list[Writing]:
    """One entry for words that stay; for the others one per time they appear, from the
    last picture without them to the next one."""
    if family.kind != LAID:
        return [Writing(family.text, family.kind, _around([words.box for _, words in seen]),
                        view.start, view.end)]
    out: list[Writing] = []
    there = {ms for ms, _ in seen}
    for ms, words in seen:
        at = times.index(ms)
        before = times[at - 1] if at else view.start
        after = times[at + 1] if at + 1 < len(times) else view.end
        if out and at and times[at - 1] in there:
            text = max(out[-1].text, words.text, key=len)  # it may have been half there
            out[-1] = replace(
                out[-1], text=text, box=_around([out[-1].box, words.box]), end=after)
        else:
            out.append(Writing(words.text, LAID, words.box, before, after))
    return out


def _chest(view: View, wearer: int, person: Callable[[Sitter], int]) -> Box | None:
    """Where the chest of this person is in a view, None when it does not show."""
    faces = [face for sitter in view.sitters if sitter.seat >= 0 and person(sitter) == wearer
             for _, face in sitter.faces]
    if not faces:
        return None
    wide, tall = median(face.width for face in faces), median(face.height for face in faces)
    x, chin = median(face.center_x for face in faces), median(
        face.y + face.height for face in faces)
    box = (max(0.0, x - _CHEST_BESIDE * wide), chin + _CHEST_FROM * tall,
           min(1.0, x + _CHEST_BESIDE * wide), min(1.0, chin + _CHEST_TO * tall))
    return box if box[1] < 0.97 else None
