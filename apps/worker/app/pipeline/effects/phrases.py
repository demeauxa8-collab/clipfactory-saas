"""Punctuated phrase and clause index over the unchanged ASR word list.

Ported from the editorial method of October (method B): punctuation from the
ASR segment texts is aligned onto words, then sentences close on . ? ! and clauses
on , ; : as well. Every boundary is a word ID; no time is invented.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass

from ...models import Transcript

_TAIL = re.compile(r"([.!?\u2026,;:]+)[\"'\u00bb\u201d)]*$")


def _norm(text: str) -> str:
    return re.sub(r"[^\w]", "", str(text).casefold())


def punctuation_marks(transcript: Transcript) -> dict[int, str]:
    """Word index -> trailing punctuation, from the words themselves or aligned segments."""
    marks: dict[int, str] = {}
    words = transcript.words
    for i, word in enumerate(words):
        tail = _TAIL.search(word.word.strip())
        if tail:
            marks[i] = tail.group(1)
    for sentence in transcript.sentences or []:
        ids = [
            i
            for i, w in enumerate(words)
            if w.end >= sentence.start - 0.08 and w.start <= sentence.end + 0.08
        ]
        tokens: list[str] = []
        for token in re.findall(r"\S+", sentence.text):
            if not _norm(token) and tokens:
                tokens[-1] += token
            else:
                tokens.append(token)
        left = [_norm(words[i].word) for i in ids]
        right = [_norm(t) for t in tokens]
        matcher = difflib.SequenceMatcher(None, left, right, autojunk=False)
        for a, b, n in matcher.get_matching_blocks():
            for k in range(n):
                tail = _TAIL.search(tokens[b + k])
                if tail and ids[a + k] not in marks:
                    marks[ids[a + k]] = tail.group(1)
    return marks


@dataclass(frozen=True)
class Phrase:
    id: int
    first_word: int
    last_word: int
    start_s: float
    end_s: float
    terminal: bool
    text: str


def _display(transcript: Transcript, marks: dict[int, str], first: int, last: int) -> str:
    parts = []
    for i in range(first, last + 1):
        word = transcript.words[i].word.strip()
        mark = marks.get(i, "")
        parts.append(word if word.endswith(mark) else word + mark)
    return " ".join(parts)


def build_phrases(
    transcript: Transcript,
    marks: dict[int, str] | None = None,
    *,
    clause_level: bool = False,
    max_words: int = 100,
    max_seconds: float = 48,
    long_pause_s: float = 0.28,
) -> list[Phrase]:
    """Sentences (or clauses) as inclusive word-ID ranges.

    A phrase closes on terminal punctuation (and, at clause level, on , ; :), or when
    it grows beyond ``max_words``/``max_seconds`` and a pause follows.
    """
    marks = punctuation_marks(transcript) if marks is None else marks
    words = transcript.words
    closing = r"[.!?\u2026,;:]" if clause_level else r"[.!?\u2026]"
    result: list[Phrase] = []
    first = 0
    for i, word in enumerate(words):
        mark = marks.get(i, "")
        terminal = bool(re.search(r"[.!?\u2026]", mark))
        closes = bool(re.search(closing, mark))
        long = i - first >= max_words or word.end - words[first].start > max_seconds
        pause = i + 1 == len(words) or words[i + 1].start - word.end > long_pause_s
        if closes or (long and pause):
            result.append(
                Phrase(
                    len(result),
                    first,
                    i,
                    words[first].start,
                    word.end,
                    terminal,
                    _display(transcript, marks, first, i),
                )
            )
            first = i + 1
    if first < len(words):
        result.append(
            Phrase(
                len(result),
                first,
                len(words) - 1,
                words[first].start,
                words[-1].end,
                False,
                _display(transcript, marks, first, len(words) - 1),
            )
        )
    return result


def phrases_in(phrases: list[Phrase], first_word: int, last_word: int) -> list[Phrase]:
    """Phrases overlapping an inclusive word range."""
    return [p for p in phrases if p.last_word >= first_word and p.first_word <= last_word]
