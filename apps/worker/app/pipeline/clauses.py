"""The episode as numbered clauses, and the silences the word clock hides.

Models that choose moments never see the word clock raw: they read clauses cut
on sentence ends and real pauses, and answer with clause IDs. A model can then
invent neither a timestamp nor a quote.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from ..models import Transcript
from .phrases import TERMINAL_RE, punctuation_marks

PAUSE_SPLIT_SECONDS = 0.45
# Past this length a clause also closes on a comma or a short breath.
SOFT_SPLIT_AFTER_SECONDS = 5.0
SOFT_SPLIT_PAUSE_SECONDS = 0.2
HARD_SPLIT_SECONDS = 8.5
_SOFT_MARK_RE = re.compile(r"[,;:]")
MIN_CLAUSES = 20  # below this there is nothing to assemble: use another method

# How long a word normally lasts. ASR clocks glue a silence to the word that
# follows it ("dans" lasting 1.7 s is a 1.3 s silence, then "dans"): on the
# measured sources almost every gap between words reads 0.00.
SPOKEN_BASE_SECONDS = 0.15
SPOKEN_LETTER_SECONDS = 0.065
SPOKEN_DIGIT_LETTERS = 4  # "150" is read "cent cinquante"
MIN_HIDDEN_PAUSE_SECONDS = 0.35
END_OF_SOURCE_PAUSE = 10.0


def pause_after(index: int, transcript: Transcript) -> float:
    """Silence after a word, including the part hidden in the next word."""
    words = transcript.words
    if index + 1 >= len(words):
        return END_OF_SOURCE_PAUSE
    following = words[index + 1]
    letters = sum(
        SPOKEN_DIGIT_LETTERS if c.isdigit() else c.isalpha() for c in following.word
    )
    hidden = (following.end - following.start) - (
        SPOKEN_BASE_SECONDS + SPOKEN_LETTER_SECONDS * letters
    )
    gap = max(0.0, following.start - words[index].end)
    return gap + (hidden if hidden >= MIN_HIDDEN_PAUSE_SECONDS else 0.0)


@dataclass(frozen=True)
class Clause:
    index: int
    from_word: int
    to_word: int
    start: float
    end: float
    text: str
    terminal: bool
    pause_after: float

    @property
    def label(self) -> str:
        return clause_label(self.index)


def clause_label(index: int) -> str:
    return f"U{index + 1:04d}"


def parse_label(value: Any, count: int) -> int | None:
    match = re.fullmatch(r"\s*U?0*([0-9]{1,6})\s*", str(value or ""), re.IGNORECASE)
    if not match:
        return None
    index = int(match.group(1)) - 1
    return index if 0 <= index < count else None


def _display(word: str, mark: str) -> str:
    stripped = word.strip()
    return stripped if not mark or stripped.endswith(mark) else stripped + mark


def build_clauses(
    transcript: Transcript, marks: dict[int, str] | None = None
) -> list[Clause]:
    """Clauses of the transcript: they end on a sentence end, on a real pause,
    on a comma or breath once they are long, and never run past 8.5 s."""
    words = transcript.words
    marks = punctuation_marks(transcript) if marks is None else marks
    clauses: list[Clause] = []
    first = 0
    for i, word in enumerate(words):
        mark = marks.get(i, "")
        pause = pause_after(i, transcript)
        length = word.end - words[first].start
        terminal = bool(TERMINAL_RE.search(mark))
        soft = length >= SOFT_SPLIT_AFTER_SECONDS and (
            bool(_SOFT_MARK_RE.search(mark)) or pause >= SOFT_SPLIT_PAUSE_SECONDS
        )
        if (
            terminal or pause >= PAUSE_SPLIT_SECONDS or soft
            or length >= HARD_SPLIT_SECONDS or i == len(words) - 1
        ):
            clauses.append(Clause(
                index=len(clauses), from_word=first, to_word=i,
                start=words[first].start, end=word.end,
                text=" ".join(
                    _display(w.word, marks.get(j, ""))
                    for j, w in enumerate(words[first:i + 1], first)
                ),
                terminal=terminal,
                pause_after=pause,
            ))
            first = i + 1
    return clauses
