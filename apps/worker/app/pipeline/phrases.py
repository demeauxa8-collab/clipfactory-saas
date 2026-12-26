"""Punctuated phrase index for the editorial selector (method B, ported).

The editorial selector never sees seconds. It reads numbered phrases built on
the ASR's own punctuation, each flagged ``terminal`` when it ends a sentence,
and answers with phrase IDs; code maps the IDs back to word indices and their
timestamps. Why this matters: on the October comparison the product pipeline
(timestamped 12 s lines, no punctuation, quoted anchors) ended clips where the
model's quote ended, mid-sentence; method B (these phrases, endings forced on
``terminal=true``) did not.

Punctuation comes from two places:
- the punctuated text of each ASR segment, aligned token by token onto its
  words (method B's ``punctuation_map``; whisper-1 words carry none);
- the words themselves when the ASR keeps it on them (whisper-large-v3 does,
  and its segment clocks can disagree with its word clocks by seconds).
"""

from __future__ import annotations

import bisect
import difflib
import re
from dataclasses import dataclass

from ..models import Transcript

TERMINAL_RE = re.compile(r"[.!?…]")
_TRAILING_PUNCTUATION_RE = re.compile(r"([.!?…,;:]+)[\"'»”)\]]*$")
SEGMENT_MATCH_SLACK_SECONDS = 0.08
# A phrase without terminal punctuation is still closed when it grows past
# these, at the next real pause (method B values).
LONG_PHRASE_WORDS = 100
LONG_PHRASE_SECONDS = 48.0
LONG_PHRASE_PAUSE_SECONDS = 0.28
_MAX_WORD_SECONDS = 5.0


@dataclass(frozen=True)
class EditorialPhrase:
    id: int
    from_word: int
    to_word: int
    start: float
    end: float
    terminal: bool
    text: str
    clock_valid: bool

    @property
    def duration(self) -> float:
        return self.end - self.start


@dataclass(frozen=True)
class PhraseIndexStats:
    phrases: int
    terminal_phrases: int
    words: int
    punctuated_words: int

    @property
    def terminal_share(self) -> float:
        return self.terminal_phrases / self.phrases if self.phrases else 0.0


def normalize_token(text: str) -> str:
    return re.sub(r"[^\w]", "", str(text).casefold())


def _segment_tokens(text: str) -> list[str]:
    tokens: list[str] = []
    for token in re.findall(r"\S+", text):
        if not normalize_token(token) and tokens:
            tokens[-1] += token  # a lone "?" belongs to the previous word
        else:
            tokens.append(token)
    return tokens


def punctuation_marks(transcript: Transcript) -> dict[int, str]:
    """Trailing punctuation per word index (e.g. {41: ".", 57: ","})."""
    words = transcript.words
    marks: dict[int, str] = {}
    starts = [word.start for word in words]
    for sentence in transcript.sentences:
        lo = bisect.bisect_left(
            starts, sentence.start - SEGMENT_MATCH_SLACK_SECONDS - _MAX_WORD_SECONDS
        )
        hi = bisect.bisect_right(starts, sentence.end + SEGMENT_MATCH_SLACK_SECONDS)
        ids = [
            i for i in range(lo, hi)
            if words[i].end >= sentence.start - SEGMENT_MATCH_SLACK_SECONDS
        ]
        tokens = _segment_tokens(sentence.text)
        if not ids or not tokens:
            continue
        matcher = difflib.SequenceMatcher(
            None,
            [normalize_token(words[i].word) for i in ids],
            [normalize_token(token) for token in tokens],
            autojunk=False,
        )
        for a, b, size in matcher.get_matching_blocks():
            for k in range(size):
                tail = _TRAILING_PUNCTUATION_RE.search(tokens[b + k])
                if tail:
                    marks[ids[a + k]] = tail.group(1)
    for i, word in enumerate(words):
        tail = _TRAILING_PUNCTUATION_RE.search(word.word.strip())
        if tail:
            marks[i] = tail.group(1)
    return marks


def _display(word: str, mark: str) -> str:
    stripped = word.strip()
    return stripped if not mark or stripped.endswith(mark) else stripped + mark


def build_phrases(
    transcript: Transcript, marks: dict[int, str] | None = None
) -> list[EditorialPhrase]:
    """Method B's phrase cut: close on terminal punctuation, or on the first
    pause after 100 words / 48 s (that long phrase is then non-terminal)."""
    words = transcript.words
    marks = punctuation_marks(transcript) if marks is None else marks
    bounds: list[tuple[int, int, bool]] = []
    lo = 0
    for i, word in enumerate(words):
        terminal = bool(TERMINAL_RE.search(marks.get(i, "")))
        long = i - lo >= LONG_PHRASE_WORDS or word.end - words[lo].start > LONG_PHRASE_SECONDS
        pause_follows = i + 1 == len(words) or (
            words[i + 1].start - word.end > LONG_PHRASE_PAUSE_SECONDS
        )
        if terminal or (long and pause_follows):
            bounds.append((lo, i, terminal))
            lo = i + 1
    if lo < len(words):
        bounds.append((lo, len(words) - 1, False))
    phrases = []
    for index, (first, last, terminal) in enumerate(bounds):
        span = words[first:last + 1]
        phrases.append(EditorialPhrase(
            id=index,
            from_word=first,
            to_word=last,
            start=words[first].start,
            end=words[last].end,
            terminal=terminal,
            text=" ".join(
                _display(w.word, marks.get(j, "")) for j, w in enumerate(span, first)
            ),
            clock_valid=all(w.end - w.start >= 0.001 for w in span),
        ))
    return phrases


def phrase_stats(
    phrases: list[EditorialPhrase], marks: dict[int, str], words: int
) -> PhraseIndexStats:
    return PhraseIndexStats(
        phrases=len(phrases),
        terminal_phrases=sum(p.terminal for p in phrases),
        words=words,
        punctuated_words=len(marks),
    )


def phrase_lines(phrases: list[EditorialPhrase]) -> str:
    """The selector's view, one line per phrase, exactly method B's format."""
    return "\n".join(
        f"P{p.id} [{p.end - p.start:.1f}s; terminal={p.terminal}; "
        f"clock_valid={p.clock_valid}] {p.text}"
        for p in phrases
    )
