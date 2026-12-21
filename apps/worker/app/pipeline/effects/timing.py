"""Conservative tightening from ASR word IDs; no model-provided seconds accepted."""

from __future__ import annotations

import math
from dataclasses import dataclass
from itertools import pairwise

from ...models import Transcript
from .captions import CaptionWord, lexical
from .settings import EffectsSettings


@dataclass(frozen=True)
class WordSelection:
    first_word: int
    last_word: int
    payoff_word_ids: tuple[int, ...] = ()
    framing: str = "locked_face"
    center_x: float = 0.5


@dataclass(frozen=True)
class KeepSpan:
    segment_index: int
    start_s: float
    end_s: float


@dataclass(frozen=True)
class Removal:
    start_s: float
    end_s: float
    reason: str
    word_ids: tuple[int, ...] = ()


@dataclass(frozen=True)
class TimingPlan:
    spans: tuple[KeepSpan, ...]
    removals: tuple[Removal, ...]
    words: tuple[CaptionWord, ...]
    warnings: tuple[str, ...]
    duration_s: float


def assert_word_safe(spans: tuple[KeepSpan, ...], transcript: Transcript) -> None:
    """Check ASR word intervals within the EDL millisecond resolution."""
    for span in spans:
        if not (
            math.isfinite(span.start_s)
            and math.isfinite(span.end_s)
            and 0 <= span.start_s < span.end_s
        ):
            raise ValueError("invalid_keep_span")
        for boundary in (span.start_s, span.end_s):
            if any(w.start + 0.0005 < boundary < w.end - 0.0005 for w in transcript.words):
                raise ValueError(f"cut_inside_word:{boundary}")


def plan_timing(
    transcript: Transcript,
    selections: tuple[WordSelection, ...],
    settings: EffectsSettings,
    *,
    tighten: bool = True,
    fillers: frozenset[str] | None = None,
    protect_before: frozenset[int] | None = None,
    ordered: bool = True,
    tighten_segments: frozenset[int] | None = None,
) -> TimingPlan:
    """Keep spans for each selection, in the given order.

    Defaults reproduce the v1 lab. The hooks lab passes its filler list, protects only
    the pause right before the payoff (``protect_before``), and places a teaser first
    (``ordered=False``, teaser left untightened via ``tighten_segments``).
    """
    words = transcript.words
    if not selections or not words:
        raise ValueError("selection_and_words_required")
    if any(
        not (math.isfinite(w.start) and math.isfinite(w.end) and 0 <= w.start <= w.end)
        for w in words
    ):
        raise ValueError("invalid_asr_clock")
    all_spans = []
    removals = []
    warnings = []
    timeline = []
    output = 0.0
    threshold = {
        "natural": settings.pause_natural_s,
        "tight": settings.pause_tight_s,
        "aggressive": settings.pause_aggressive_s,
    }[settings.pace]
    if fillers is None:
        fillers = {"fr": {"euh", "hum", "genre"}, "en": {"um", "uh"}}.get(
            (transcript.language or "").lower()[:2], set()
        )
    baseline_duration = sum(
        words[s.last_word].end - words[s.first_word].start
        for s in selections
        if 0 <= s.first_word <= s.last_word < len(words)
    )
    budget = baseline_duration * settings.max_removed_fraction
    last_cut = -math.inf
    previous_last = -1
    for segment_index, selection in enumerate(selections):
        first, last = selection.first_word, selection.last_word
        if not 0 <= first <= last < len(words) or (ordered and first <= previous_last):
            raise ValueError("invalid_or_unordered_word_selection")
        if any(not first <= i <= last for i in selection.payoff_word_ids):
            raise ValueError("payoff_outside_selection")
        if selection.framing not in {"locked_face", "fit_blur"} or not 0 <= selection.center_x <= 1:
            raise ValueError("invalid_framing")
        previous_last = last
        if any(b.start < a.start for a, b in pairwise(words[first : last + 1])):
            raise ValueError("invalid_selected_asr_clock")
        if any(words[i].end <= words[i].start for i in range(first, last + 1)):
            raise ValueError("unresolved_zero_duration_word")
        start = words[first].start
        end = words[last].end
        candidates = []
        protected = (
            set(selection.payoff_word_ids) if protect_before is None else set(protect_before)
        )
        if tighten and (tighten_segments is None or segment_index in tighten_segments):
            for i in range(first, last):
                left, right = words[i], words[i + 1]
                gap = right.start - left.end
                if i + 1 in protected:
                    continue  # preserve tension immediately before the payoff
                if gap > settings.max_unverified_gap_s:
                    warnings.append(f"unverified_asr_gap:{i}:{gap:.3f}")
                    continue
                if gap > threshold:
                    candidates.append(
                        Removal(
                            left.end + settings.retained_pause_s / 2,
                            right.start - settings.retained_pause_s / 2,
                            "silence",
                        )
                    )
            for i in range(first + 1, last):
                w = words[i]
                if (
                    lexical(w.word) in fillers
                    and i not in selection.payoff_word_ids
                    and i + 1 not in selection.payoff_word_ids
                    and w.start - words[i - 1].end >= settings.filler_isolation_s
                    and words[i + 1].start - w.end >= settings.filler_isolation_s
                ):
                    candidates.append(Removal(w.start, w.end, "filler", (i,)))
        chosen = []
        for cut in sorted(candidates, key=lambda c: c.start_s):
            amount = cut.end_s - cut.start_s
            if (
                cut.start_s - last_cut < settings.min_cut_gap_s
                or amount > budget
                or (chosen and cut.start_s < chosen[-1].end_s)
            ):
                continue
            # Overlapping ASR words forbid a cut even when the neighbour gap looks valid.
            if any(w.start < cut.start_s < w.end or w.start < cut.end_s < w.end for w in words):
                warnings.append("overlap_prevents_cut")
                continue
            chosen.append(cut)
            budget -= amount
            last_cut = cut.end_s
        cursor = start
        for cut in chosen:
            if cut.start_s > cursor:
                all_spans.append(KeepSpan(segment_index, cursor, cut.start_s))
            cursor = cut.end_s
        if cursor < end:
            all_spans.append(KeepSpan(segment_index, cursor, end))
        removals.extend(chosen)
    spans = tuple(all_spans)
    assert_word_safe(spans, transcript)
    for span in spans:
        selection = selections[span.segment_index]
        for i in range(selection.first_word, selection.last_word + 1):
            word = words[i]
            if span.start_s - 1e-6 <= word.start and word.end <= span.end_s + 1e-6:
                timeline.append(
                    CaptionWord(
                        i,
                        word.word,
                        output + word.start - span.start_s,
                        output + word.end - span.start_s,
                    )
                )
        output += span.end_s - span.start_s
    return TimingPlan(spans, tuple(removals), tuple(timeline), tuple(warnings), output)
