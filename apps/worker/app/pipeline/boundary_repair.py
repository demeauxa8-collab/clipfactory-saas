"""Deterministic validation and repair of editorial candidates (phrase IDs).

Method B rejected a candidate whose last phrase was not terminal; it had no
repair. This module adds the repair B1 specified (docs/specs/B1-endings-
openings.md §3-4), in phrase units so a boundary is always a sentence boundary:

- ending not on a terminal phrase, or on a connector that calls for a
  continuation ("et", "mais", "so"...): extend to the next terminal phrase if
  the clip stays within the duration cap and the speech does not cross a long
  pause (a likely change of speaker or topic, the "Comment ça va frérot"
  overflow); else shorten to the previous terminal phrase; else reject;
- opening on a connector that needs the previous sentence ("Et donc",
  "Mais", "Because"): pull in the previous phrase under the same limits; else
  start on the next phrase; else reject;
- total duration outside 18-60 s: shorten or extend the last segment on
  terminal phrases towards 22-58 s; else reject.

Every change is recorded as a RepairNote; nothing here produces a second that
does not come from the ASR word clock.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..models import Transcript
from .phrases import EditorialPhrase, normalize_token

TARGET_MIN_SECONDS = 22.0
TARGET_MAX_SECONDS = 58.0
ACCEPT_MIN_SECONDS = 18.0
ACCEPT_MAX_SECONDS = 60.0
MIN_SEGMENT_SECONDS = 3.0
MAX_SEGMENTS = 2
# A pause this long between two phrases is treated as a turn: never extend
# a clip across it.
TURN_GAP_SECONDS = 1.2
MAX_OPENING_STEPS_BACK = 2

# Same closed list as the golden metric (docs/specs/B1: "la même que la
# métrique B0"): a clip must not end on a word that calls for a continuation.
ENDING_CONNECTORS = frozenset(
    (
        "et mais donc si que parce alors car lorsque puisque avec pour de du des un une le la "
        "les au aux and but so if that because when with for of the a an to or"
    ).split()
)
# Openers that only make sense after the previous sentence. Narrower than the
# golden metric's list on purpose: pronouns ("on", "il", "ce") and "si",
# "quand", "when", "if" open self-contained sentences too often to be repaired
# blindly; the editorial audit judges those.
DEPENDENT_OPENERS = frozenset(
    "et mais donc alors car parce puisque sinon and but so because or".split()
)


class EditorialRejection(ValueError):
    """The candidate cannot be made valid; ``reason`` is a closed code."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class RepairNote:
    action: str
    segment: int
    before: tuple[int, int]
    after: tuple[int, int]
    reason: str


@dataclass
class RepairedSpans:
    spans: list[tuple[int, int]]  # inclusive phrase IDs per segment
    notes: list[RepairNote] = field(default_factory=list)


def _first_word(phrase: EditorialPhrase, transcript: Transcript) -> str:
    return normalize_token(transcript.words[phrase.from_word].word)


def _last_word(phrase: EditorialPhrase, transcript: Transcript) -> str:
    return normalize_token(transcript.words[phrase.to_word].word)


def segment_seconds(span: tuple[int, int], phrases: list[EditorialPhrase]) -> float:
    return phrases[span[1]].end - phrases[span[0]].start


def total_seconds(spans: list[tuple[int, int]], phrases: list[EditorialPhrase]) -> float:
    return sum(segment_seconds(span, phrases) for span in spans)


def _ends_cleanly(phrase: EditorialPhrase, transcript: Transcript) -> bool:
    return phrase.terminal and _last_word(phrase, transcript) not in ENDING_CONNECTORS


def _continuous(phrases: list[EditorialPhrase], first: int, last: int) -> bool:
    """No turn-sized pause between consecutive phrases first..last."""
    return all(
        phrases[i + 1].start - phrases[i].end <= TURN_GAP_SECONDS for i in range(first, last)
    )


def _parse_spans(raw: object, phrase_count: int) -> list[tuple[int, int]]:
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_SEGMENTS:
        raise EditorialRejection("segment_count")
    spans = []
    for item in raw:
        if not isinstance(item, dict):
            raise EditorialRejection("invalid_phrase_ids")
        a, b = item.get("from_phrase"), item.get("to_phrase")
        if type(a) is not int or type(b) is not int or not 0 <= a <= b < phrase_count:
            raise EditorialRejection("invalid_phrase_ids")
        spans.append((a, b))
    if len(spans) == 2 and spans[1][0] <= spans[0][1]:
        raise EditorialRejection("order_overlap")
    return spans


def repair_candidate(
    raw_segments: object,
    phrases: list[EditorialPhrase],
    transcript: Transcript,
) -> RepairedSpans:
    """Validate a selector answer and repair its boundaries, or raise."""
    spans = _parse_spans(raw_segments, len(phrases))
    result = RepairedSpans(spans=list(spans))

    def limit_after(index: int) -> int:
        # A segment may grow up to just before the next segment (or the end).
        return result.spans[index + 1][0] - 1 if index + 1 < len(result.spans) else len(phrases) - 1

    def limit_before(index: int) -> int:
        return result.spans[index - 1][1] + 1 if index > 0 else 0

    def others(index: int) -> float:
        return sum(
            segment_seconds(span, phrases) for j, span in enumerate(result.spans) if j != index
        )

    # 1. Endings: every segment ends on a clean terminal phrase.
    for index, (a, b) in enumerate(list(result.spans)):
        if _ends_cleanly(phrases[b], transcript):
            continue
        fixed = None
        for c in range(b + 1, limit_after(index) + 1):
            if not _continuous(phrases, b, c):
                break
            if others(index) + segment_seconds((a, c), phrases) > TARGET_MAX_SECONDS:
                break
            if _ends_cleanly(phrases[c], transcript):
                fixed = ("extended_end", (a, c))
                break
        if fixed is None:
            for c in range(b - 1, a - 1, -1):
                if not _ends_cleanly(phrases[c], transcript):
                    continue
                if segment_seconds((a, c), phrases) < MIN_SEGMENT_SECONDS:
                    break
                fixed = ("shortened_end", (a, c))
                break
        if fixed is None:
            raise EditorialRejection("nonterminal_ending")
        action, span = fixed
        result.notes.append(RepairNote(action, index, (a, b), span, "ending_not_terminal"))
        result.spans[index] = span

    # 2. Openings: no segment opens on a connector needing the previous sentence.
    for index, (a, b) in enumerate(list(result.spans)):
        if _first_word(phrases[a], transcript) not in DEPENDENT_OPENERS:
            continue
        fixed = None
        start = a
        for _step in range(MAX_OPENING_STEPS_BACK):
            start -= 1
            if start < limit_before(index) or not _continuous(phrases, start, a):
                break
            if others(index) + segment_seconds((start, b), phrases) > TARGET_MAX_SECONDS:
                break
            if _first_word(phrases[start], transcript) not in DEPENDENT_OPENERS:
                fixed = ("extended_start", (start, b))
                break
        if fixed is None:
            for start in range(a + 1, b + 1):
                if _first_word(phrases[start], transcript) in DEPENDENT_OPENERS:
                    continue
                if segment_seconds((start, b), phrases) < MIN_SEGMENT_SECONDS:
                    break
                fixed = ("advanced_start", (start, b))
                break
        if fixed is None:
            raise EditorialRejection("dependent_opening")
        action, span = fixed
        result.notes.append(RepairNote(action, index, (a, b), span, "dependent_opening"))
        result.spans[index] = span

    # 3. Clock: a word without duration cannot be cut on reliably.
    for a, b in result.spans:
        if not all(phrases[p].clock_valid for p in range(a, b + 1)):
            raise EditorialRejection("unresolved_asr_clock")

    # 4. Duration, on the last segment, in terminal phrase steps.
    last = len(result.spans) - 1
    a, b = result.spans[last]
    total = total_seconds(result.spans, phrases)
    if total > ACCEPT_MAX_SECONDS:
        fixed_span = None
        for c in range(b - 1, a - 1, -1):
            if not _ends_cleanly(phrases[c], transcript):
                continue
            shorter = others(last) + segment_seconds((a, c), phrases)
            if shorter <= TARGET_MAX_SECONDS and segment_seconds((a, c), phrases) >= (
                MIN_SEGMENT_SECONDS
            ):
                fixed_span = (a, c)
                break
        if fixed_span is None or total_seconds(
            [*result.spans[:last], fixed_span], phrases
        ) < ACCEPT_MIN_SECONDS:
            raise EditorialRejection("too_long")
        result.notes.append(RepairNote("shortened_to_fit", last, (a, b), fixed_span, "too_long"))
        result.spans[last] = fixed_span
    elif total < ACCEPT_MIN_SECONDS:
        fixed_span = None
        for c in range(b + 1, limit_after(last) + 1):
            if not _continuous(phrases, b, c):
                break
            longer = others(last) + segment_seconds((a, c), phrases)
            if longer > TARGET_MAX_SECONDS:
                break
            if _ends_cleanly(phrases[c], transcript) and longer >= TARGET_MIN_SECONDS:
                fixed_span = (a, c)
                break
        if fixed_span is None:
            raise EditorialRejection("too_short")
        result.notes.append(RepairNote("extended_to_fit", last, (a, b), fixed_span, "too_short"))
        result.spans[last] = fixed_span
    for a, b in result.spans:
        if segment_seconds((a, b), phrases) < MIN_SEGMENT_SECONDS:
            raise EditorialRejection("segment_too_short")
    return result


def word_bounds(
    spans: list[tuple[int, int]], phrases: list[EditorialPhrase]
) -> list[tuple[int, int]]:
    return [(phrases[a].from_word, phrases[b].to_word) for a, b in spans]


def shorten_last_segment(
    spans: list[tuple[int, int]], phrases: list[EditorialPhrase], transcript: Transcript
) -> list[tuple[int, int]] | None:
    """Pull the last segment's end back one clean terminal phrase, within limits.

    Used when the audio shows speech the ASR did not transcribe right after
    the end (a transcript hole): the clip must end before it.
    """
    a, b = spans[-1]
    for c in range(b - 1, a - 1, -1):
        if not _ends_cleanly(phrases[c], transcript):
            continue
        candidate = [*spans[:-1], (a, c)]
        if (
            segment_seconds((a, c), phrases) >= MIN_SEGMENT_SECONDS
            and total_seconds(candidate, phrases) >= ACCEPT_MIN_SECONDS
        ):
            return candidate
        return None
    return None


def next_clean_ending(
    spans: list[tuple[int, int]], phrases: list[EditorialPhrase], transcript: Transcript
) -> list[tuple[int, int]] | None:
    """Extend the last segment to the next clean terminal phrase, if it stays
    continuous (no turn-sized pause) and within the 58 s target."""
    a, b = spans[-1]
    for c in range(b + 1, len(phrases)):
        if not _continuous(phrases, b, c):
            return None
        candidate = [*spans[:-1], (a, c)]
        if total_seconds(candidate, phrases) > TARGET_MAX_SECONDS:
            return None
        if _ends_cleanly(phrases[c], transcript):
            return candidate
    return None
