"""Top vs bottom comparison: medians, frequencies and two small-sample tests."""

from __future__ import annotations

import math
import statistics
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from .schema import ShortReading

NUMERIC: dict[str, Callable[[ShortReading], float | None]] = {
    "duration_s": lambda r: r.duration_s,
    "first_cut_s": lambda r: r.first_cut_s,
    "cuts_per_10s": lambda r: r.cuts_per_10s,
    "median_shot_s": lambda r: r.median_shot_s,
    "speech_starts_s": lambda r: r.speech_starts_s,
    "hook_text_chars": lambda r: len(r.hook_text_on_screen) if r.hook_text_on_screen else None,
    "hook_text_visible_until_s": lambda r: r.hook_text_visible_until_s,
    "caption_words_per_group": lambda r: r.caption_words_per_group if r.captions_present else None,
    "zooms_per_10s": lambda r: r.zoom_count / r.duration_s * 10,
    "broll_per_10s": lambda r: r.broll_count / r.duration_s * 10,
}

BINARY: dict[str, Callable[[ShortReading], bool]] = {
    "hook_text_present": lambda r: r.hook_text_on_screen is not None,
    "hook_text_top": lambda r: r.hook_text_position == "top",
    "hook_text_whole_video": lambda r: (
        r.hook_text_on_screen is not None
        and r.hook_text_visible_until_s is not None
        and r.hook_text_visible_until_s >= r.duration_s - 1.0
    ),
    "speech_within_0_5s": lambda r: r.speech_starts_s is not None and r.speech_starts_s <= 0.5,
    "first_cut_before_1_5s": lambda r: r.first_cut_s is not None and r.first_cut_s <= 1.5,
    "first_cut_before_3s": lambda r: r.first_cut_s is not None and r.first_cut_s <= 3.0,
    "hook_reveals_payoff": lambda r: r.hook_reveals_payoff,
    "hook_has_number": lambda r: r.hook_has_number,
    "hook_has_stakes": lambda r: r.hook_has_stakes,
    "captions_present": lambda r: r.captions_present,
    "captions_upper": lambda r: r.caption_case == "upper",
    "caption_emphasis": lambda r: r.caption_emphasis_color is not None,
    "zoom_used": lambda r: r.zoom_count > 0,
    "broll_used": lambda r: r.broll_count > 0,
    "music": lambda r: r.music,
    "ending_call_to_action": lambda r: r.ending == "call_to_action",
    "ending_punchline": lambda r: r.ending == "punchline",
    "ending_loop": lambda r: r.ending == "loop",
}

CATEGORICAL: dict[str, Callable[[ShortReading], str]] = {
    "hook_formula": lambda r: r.hook_formula,
    "opening_technique": lambda r: r.opening_technique,
    "hook_text_position": lambda r: r.hook_text_position,
    "zoom_style": lambda r: r.zoom_style,
    "caption_case": lambda r: r.caption_case,
    "caption_position": lambda r: r.caption_position,
    "caption_emphasis_color": lambda r: (r.caption_emphasis_color or "none").lower(),
    "layout": lambda r: r.layout,
    "structure": lambda r: r.structure,
    "ending": lambda r: r.ending,
}


@dataclass(frozen=True)
class NumericSummary:
    n: int
    median: float | None
    q1: float | None
    q3: float | None


def summarize(values: list[float]) -> NumericSummary:
    if not values:
        return NumericSummary(0, None, None, None)
    ordered = sorted(values)
    if len(ordered) == 1:
        return NumericSummary(1, ordered[0], ordered[0], ordered[0])
    q1, median, q3 = statistics.quantiles(ordered, n=4, method="inclusive")
    return NumericSummary(len(ordered), median, q1, q3)


def mann_whitney_p(a: list[float], b: list[float]) -> float | None:
    """Two-sided Mann-Whitney U with the normal approximation and tie correction."""
    n1, n2 = len(a), len(b)
    if n1 < 3 or n2 < 3:
        return None
    combined = sorted([(v, 0) for v in a] + [(v, 1) for v in b])
    ranks = [0.0] * len(combined)
    ties = 0.0
    i = 0
    while i < len(combined):
        j = i
        while j + 1 < len(combined) and combined[j + 1][0] == combined[i][0]:
            j += 1
        for k in range(i, j + 1):
            ranks[k] = (i + j) / 2 + 1
        t = j - i + 1
        ties += t**3 - t
        i = j + 1
    r1 = sum(rank for rank, (_, side) in zip(ranks, combined, strict=True) if side == 0)
    u = r1 - n1 * (n1 + 1) / 2
    n = n1 + n2
    variance = n1 * n2 / 12 * ((n + 1) - ties / (n * (n - 1)))
    if variance <= 0:
        return 1.0
    z = (abs(u - n1 * n2 / 2) - 0.5) / math.sqrt(variance)
    return max(0.0, min(1.0, math.erfc(max(z, 0) / math.sqrt(2))))


def fisher_p(a_yes: int, a_n: int, b_yes: int, b_n: int) -> float:
    """Two-sided Fisher exact test on a 2x2 table."""
    total_yes = a_yes + b_yes
    total = a_n + b_n

    def prob(x: int) -> float:
        return math.comb(a_n, x) * math.comb(b_n, total_yes - x) / math.comb(total, total_yes)

    observed = prob(a_yes)
    low, high = max(0, total_yes - b_n), min(a_n, total_yes)
    return min(1.0, sum(prob(x) for x in range(low, high + 1) if prob(x) <= observed * (1 + 1e-9)))


def compare(top: list[ShortReading], bottom: list[ShortReading]) -> dict[str, Any]:
    numeric = {}
    for name, getter in NUMERIC.items():
        a = [v for v in (getter(r) for r in top) if v is not None]
        b = [v for v in (getter(r) for r in bottom) if v is not None]
        numeric[name] = {
            "top": summarize(a).__dict__,
            "bottom": summarize(b).__dict__,
            "p_mann_whitney": mann_whitney_p(a, b),
        }
    binary = {}
    for name, getter in BINARY.items():
        a_yes = sum(getter(r) for r in top)
        b_yes = sum(getter(r) for r in bottom)
        binary[name] = {
            "top": [a_yes, len(top)],
            "bottom": [b_yes, len(bottom)],
            "p_fisher": fisher_p(a_yes, len(top), b_yes, len(bottom)) if top and bottom else None,
        }
    categorical = {
        name: {
            "top": dict(Counter(getter(r) for r in top).most_common()),
            "bottom": dict(Counter(getter(r) for r in bottom).most_common()),
        }
        for name, getter in CATEGORICAL.items()
    }
    return {
        "n_top": len(top),
        "n_bottom": len(bottom),
        "numeric": numeric,
        "binary": binary,
        "categorical": categorical,
    }
