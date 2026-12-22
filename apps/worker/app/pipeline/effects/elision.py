"""Display-only repair of French elisions and hyphenations split by the ASR.

Two ASR families split words differently: whisper-1 drops the apostrophe
("quelqu" + "un"), whisper-large-v3 moves it to the next token ("c" + "'est").
Hyphenated forms also arrive in pieces ("là" + "-bas"). Captions show the joined
word; the source word IDs and clocks stay untouched (the first ID is kept).

The production fusion (``transcribe.merge_french_elisions``) misses "quelqu",
"presqu", apostrophe-led and hyphen-led tokens: flagged for a pipeline fix.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from .captions import CaptionWord

APOSTROPHE = "\u2019"
# Stems that elide before a vowel or a mute h.
_STEMS = frozenset("j l d c s n m t qu jusqu lorsqu puisqu quoiqu quelqu presqu entr".split())
_VOWELS = "aeiouyéèêëàâîïôûùœh"
_QUOTES = "'\u2019"


@dataclass(frozen=True)
class Fusion:
    first_word_id: int
    last_word_id: int
    text: str


def _bare(text: str) -> str:
    return text.strip().strip('"«»“”()[]').casefold()


def _joinable(left: CaptionWord, right: CaptionWord, max_gap_s: float) -> bool:
    # Only words that follow each other on the output clock: never across a cut
    # that moved them apart, never across a reordered teaser.
    return right.word_id == left.word_id + 1 and 0 <= right.start_s - left.end_s <= max_gap_s


def _fuse_text(left: str, right: str) -> str | None:
    a, b = left.strip(), right.strip()
    if not a or not b:
        return None
    if b[0] in _QUOTES and len(b) > 1:  # "c" + "'est"
        return a.rstrip(_QUOTES) + APOSTROPHE + b[1:]
    if a[-1] in _QUOTES and len(a) > 1:  # "j'" + "ai"
        return a[:-1] + APOSTROPHE + b
    if b.startswith("-") and len(b) > 1 and not a.endswith("-"):  # "là" + "-bas"
        return a + b
    stem = _bare(a)
    if stem in _STEMS and _bare(b)[:1] in _VOWELS:
        return a + APOSTROPHE + b
    if stem == "aujourd" and _bare(b).startswith("hui"):
        return a + APOSTROPHE + b
    return None


def fuse_caption_words(
    words: tuple[CaptionWord, ...], *, max_gap_s: float = 0.25
) -> tuple[tuple[CaptionWord, ...], tuple[Fusion, ...]]:
    """Join split elisions/hyphenations for display. Returns words and what was joined."""
    result: list[CaptionWord] = []
    fusions: list[Fusion] = []
    group_last: dict[int, int] = {}
    for word in words:
        if result and _joinable(_last_source(result[-1], group_last), word, max_gap_s):
            joined = _fuse_text(result[-1].text, word.text)
            if joined is not None:
                previous = result[-1]
                result[-1] = replace(previous, text=joined, end_s=max(previous.end_s, word.end_s))
                group_last[previous.word_id] = word.word_id
                fusions.append(Fusion(previous.word_id, word.word_id, joined))
                continue
        result.append(word)
    return tuple(result), tuple(fusions)


def _last_source(word: CaptionWord, group_last: dict[int, int]) -> CaptionWord:
    """The last source word already folded into ``word`` (for chains like "aujourd'hui")."""
    last_id = group_last.get(word.word_id, word.word_id)
    return replace(word, word_id=last_id)
