"""The words a finished clip writes, for its owner to put one right.

`words_of` lists them as a person reads them, once each, whatever the number of places the timeline
writes them in. `respelled` is the same timeline with some of them written otherwise: same times,
same pictures, same sound. A word is known by its number in that list, so both always read the
timeline the clip was delivered with, never one that was already corrected.
"""

from __future__ import annotations

import copy
import re
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from itertools import islice
from typing import Any, Literal

from . import headline
from .timeline import (
    BIG_SIZE,
    CAPTION_SIZE,
    COUNTER_SIZE,
    COUNTER_WIDE,
    NOTE_SIZE,
    bare,
    sized,
)

Kind = Literal["title", "said", "added"]  # added: a note or a count, that nobody says
Raw = dict[str, Any]
SAME_MOMENT_MS = 500  # a word of a card and of its caption begin this close
LONGEST_TEXT = 20_000  # characters of one text about a clip
_MARKS = " ,.;:…«»\"“”!?()*"


@dataclass
class _Word:
    kind: Kind
    at: int
    text: str
    places: list[tuple[int, int]] = field(default_factory=list)  # (written text, rank in it)


def words_of(timeline: Mapping[str, Any]) -> list[Raw]:
    """{kind, at, text}: the top first, then the rest as the clip goes."""
    return [{"kind": w.kind, "at": w.at, "text": w.text} for w in _words(_texts(timeline))]


def respelled(timeline: Mapping[str, Any], edits: Mapping[int, str]) -> Raw:
    """`edits`: what some words become, by number; nothing for a word that goes. A text with no
    word left goes too."""
    line = copy.deepcopy(dict(timeline))
    texts = _texts(line)
    changes: defaultdict[int, dict[int, str]] = defaultdict(dict)
    for n, word in enumerate(_words(texts)):
        for text, rank in word.places if n in edits else ():
            changes[text][rank] = edits[n]
    for text, new in changes.items():
        track, raw = texts[text]
        if not _write(track, raw, new):
            line[track] = [other for other in line[track] if other is not raw]
    return line


def renamed(
    words: Sequence[Mapping[str, Any]], made: Mapping[int, str], asked: Mapping[int, str]
) -> dict[str, str]:
    """What is put right everywhere the clip writes it, between two states of its edits: the old
    spelling and the new one. It is then wrong in the other texts about the clip as well."""
    before, after = _names(words, made), _names(words, asked)
    return {before.get(was, was): name for was, name in after.items() if before.get(was) != name}


def put_right(text: str, names: Mapping[str, str]) -> str:
    """All of them at once: what was just written is never read again, and two words may swap."""
    new = {was.casefold(): name for was, name in names.items()}
    if not new:
        return text
    any_of = "|".join(re.escape(was) for was in sorted(new, key=len, reverse=True))
    right = re.sub(rf"(?<!\w)(?:{any_of})(?!\w)",
                   lambda found: new.get(found[0].casefold(), found[0]), text, flags=re.IGNORECASE)
    # Every correction starts from the one before: a text that only grows keeps its old words.
    return right if len(right) <= max(len(text), LONGEST_TEXT) else text


def _names(words: Sequence[Mapping[str, Any]], edits: Mapping[int, str]) -> dict[str, str]:
    names, found = [plain(word["text"]).casefold() for word in words], {}
    for n, new in edits.items():
        end = n + 1
        while edits.get(end) == "":
            end += 1
        was = names[n:end]
        places = [i for i in range(len(names)) if names[i : i + len(was)] == was]
        # A mark alone, a question mark for instance, is no word to look for in another text.
        if any(was) and plain(new) and all(plain(edits.get(i, "")) == plain(new) for i in places):
            found[" ".join(was)] = plain(new)
    return found


def plain(text: str) -> str:
    """A word without the marks of its sentence, of a note or of a quote."""
    return text.strip(_MARKS)


def _texts(line: Mapping[str, Any]) -> list[tuple[str, Raw]]:
    return [(track, raw) for track in ("bands", "captions", "cards") for raw in line.get(track, ())]


def _words(texts: Sequence[tuple[str, Raw]]) -> list[_Word]:
    title: list[_Word] = []
    rest: list[_Word] = []
    before: tuple[Raw, list[_Word]] | None = None  # the caption before, and its words
    added: dict[tuple[str, str], list[_Word]] = {}
    for n, (track, raw) in enumerate(texts):
        spoken = raw.get("words")
        if track == "cards":
            for rank, word in enumerate(spoken):
                _heard_at(rest, word).places.append((n, rank))
            continue
        if spoken:
            fresh = [_Word("said", word["at"], word["text"]) for word in spoken]
            found = before[1] if before and _two_halves(before[0], raw) else fresh
            before = raw, found
        else:
            kind: Kind = "title" if track == "bands" else "added"
            fresh = [_Word(kind, raw["at"], word) for word in _plain_words(raw)]
            # a note written again on the next picture is the same note
            same = (raw["style"], raw["text"]) if kind == "added" else (track, str(n))
            found = added.setdefault(same, fresh)
        if found is fresh:
            (title if track == "bands" else rest).extend(fresh)
        for rank, word in enumerate(found):
            word.places.append((n, rank))
    return title + sorted(rest, key=lambda word: word.at)


def _two_halves(one: Raw, other: Raw) -> bool:
    """A caption said over a cut is written on both sides of it, at two heights. The renderer puts
    them together by the same rule (tracks/texts.py)."""
    return (one["until"], one["text"], one["style"]) == (
        other["at"], other["text"], other["style"]) and one["y"] != other["y"]


def _heard_at(words: list[_Word], shown: Raw) -> _Word:
    """The word a card shows alone on the screen: its caption is there too, underneath."""
    same = [w for w in words
            if w.kind == "said" and bare(w.text).casefold() == bare(shown["text"]).casefold()
            and abs(w.at - shown["at"]) <= SAME_MOMENT_MS]
    if not same:
        same = [_Word("said", shown["at"], shown["text"])]
        words += same
    return min(same, key=lambda w: abs(w.at - shown["at"]))


def _plain_words(raw: Raw) -> list[str]:
    return raw["text"].strip("*").split()


def _write(track: str, raw: Raw, new: Mapping[int, str]) -> bool:
    """Whether anything is left to read."""
    if track == "cards":
        raw["words"] = [{**word, "text": bare(new.get(rank, word["text"]))}
                        for rank, word in enumerate(raw["words"]) if new.get(rank) != ""]
        return bool(raw["words"])
    if raw.get("words"):
        shown = _shown(raw)
        raw["text"] = " ".join(filter(None, (
            bare(new[rank]) if rank in new else word for rank, word in enumerate(shown))))
        raw["words"] = [{**word, "text": new.get(rank, word["text"])}
                        for rank, word in enumerate(raw["words"]) if new.get(rank) != ""]
        raw["size"] = sized(raw["text"], BIG_SIZE if raw["style"] == "big" else CAPTION_SIZE)
        return bool(raw["text"])
    text = " ".join(filter(None, (
        new.get(rank, word) for rank, word in enumerate(_plain_words(raw)))))
    if track == "bands":
        raw["text"] = headline.lines(text) if text else ""
    elif raw["style"] == "direction":
        raw["text"] = f"*{text}*"
        raw["size"] = sized(raw["text"], NOTE_SIZE)
    else:
        raw["text"] = text
        raw["size"] = sized(text, COUNTER_SIZE, COUNTER_WIDE)
    return bool(text)


def _shown(raw: Raw) -> list[str]:
    """What the screen shows of each word of a caption: « Le » may be « le » there."""
    letters = iter(raw["text"].split())
    return [" ".join(islice(letters, len(bare(word["text"]).split()))) for word in raw["words"]]
