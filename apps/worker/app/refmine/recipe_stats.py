"""Top vs bottom thirds of recovered edits, and Shorts of one episode against each other.

Shorts of one channel resemble each other, so pooled p-values are optimistic. Each
comparison also gets a permutation p-value that only swaps tiers inside a channel.
"""

from __future__ import annotations

import math
import random
import statistics
from collections import defaultdict
from collections.abc import Callable
from itertools import combinations
from typing import Any

from .synthesis import fisher_p, mann_whitney_p, summarize

BINARY: dict[str, Callable[[dict[str, Any]], bool]] = {
    "opens_with_a_later_line": lambda r: r["features"]["end_first"],
    "teaser_replayed_in_full": lambda r: r["features"]["teaser_outcome"] == "replayed",
    "order_changed": lambda r: r["features"]["end_first"] or r["features"]["backward_jumps"] > 0,
    "no_real_jump": lambda r: r["features"]["jumps"] == 0,
    "several_moments": lambda r: r["features"]["moments"] > 1,
    "loops_to_start": lambda r: r["features"]["loops_to_start"],
    "in_first_tenth_of_episode": lambda r: r["features"]["position"] < 0.1,
    "extra_head_over_2s": lambda r: r["features"]["unmatched_head_s"] > 2,
    "extra_tail_over_3s": lambda r: r["features"]["unmatched_tail_s"] > 3,
    "sped_up": lambda r: r["features"]["speed"] >= 1.05,
}

NUMERIC: dict[str, Callable[[dict[str, Any]], float | None]] = {
    "short_duration_s": lambda r: r["short_duration_s"],
    "jumps": lambda r: r["features"]["jumps"],
    "jumps_per_10s": lambda r: 10 * r["features"]["jumps"] / r["short_duration_s"],
    "tightened_pauses": lambda r: r["features"]["tightened_pauses"],
    "skipped_s": lambda r: r["features"]["skipped_s"],
    "source_span_s": lambda r: r["features"]["source_span_s"],
    "compression": lambda r: r["features"]["compression"],
    "position": lambda r: r["features"]["position"],
    "teaser_s": lambda r: r["features"]["teaser_s"],
    "replay_percentile": lambda r: r["replay_percentile"],
}


def within_channel_p(
    rows: list[dict[str, Any]],
    getter: Callable[[dict[str, Any]], float | None],
    *,
    draws: int = 5000,
    seed: int = 7,
) -> tuple[float | None, int]:
    """Two-sided permutation p-value with tiers shuffled inside each channel, and the
    number of Shorts that inform it (channels holding both tiers)."""
    groups: dict[str, list[tuple[float, bool]]] = defaultdict(list)
    for row in rows:
        value = getter(row)
        if value is not None:
            groups[row["channel_id"]].append((float(value), row["tier"] == "top"))
    mixed = [g for g in groups.values() if len({t for _, t in g}) == 2]
    size = sum(map(len, mixed))
    if size < 8:
        return None, size

    def statistic(samples: list[list[tuple[float, bool]]]) -> float:
        total = 0.0
        for group in samples:
            top = [v for v, t in group if t]
            low = [v for v, t in group if not t]
            total += len(group) * (statistics.fmean(top) - statistics.fmean(low))
        return total

    rng = random.Random(seed)
    observed = abs(statistic(mixed))
    hits = 0
    for _ in range(draws):
        shuffled = []
        for group in mixed:
            tiers = [t for _, t in group]
            rng.shuffle(tiers)
            shuffled.append([(v, t) for (v, _), t in zip(group, tiers, strict=True)])
        hits += abs(statistic(shuffled)) >= observed - 1e-9
    return (hits + 1) / (draws + 1), size


def sign_test_p(values: list[float], centre: float) -> float | None:
    """Two-sided sign test against ``centre``."""
    kept = [v for v in values if v != centre]
    n, above = len(kept), sum(v > centre for v in kept)
    if n < 5:
        return None
    tail = sum(math.comb(n, k) for k in range(max(above, n - above), n + 1)) / 2**n
    return min(1.0, 2 * tail)


def compare_recipes(rows: list[dict[str, Any]]) -> dict[str, Any]:
    top = [r for r in rows if r["tier"] == "top"]
    low = [r for r in rows if r["tier"] == "bottom"]
    result: dict[str, Any] = {
        "n_top": len(top),
        "n_bottom": len(low),
        "channels": len({r["channel_id"] for r in rows}),
        "episodes": len({r["episode_id"] for r in rows}),
        "binary": {},
        "numeric": {},
    }
    for name, test in BINARY.items():
        a, b = sum(map(test, top)), sum(map(test, low))
        inside, size = within_channel_p(rows, test)
        result["binary"][name] = {
            "all": [a + b, len(rows)],
            "top": [a, len(top)],
            "bottom": [b, len(low)],
            "p_fisher": fisher_p(a, len(top), b, len(low)) if top and low else None,
            "p_within_channel": inside,
            "n_within_channel": size,
        }
    for name, getter in NUMERIC.items():
        a = [v for v in map(getter, top) if v is not None]
        b = [v for v in map(getter, low) if v is not None]
        inside, size = within_channel_p(rows, getter)
        result["numeric"][name] = {
            "all": summarize(a + b).__dict__,
            "top": summarize(a).__dict__,
            "bottom": summarize(b).__dict__,
            "p_mann_whitney": mann_whitney_p(a, b),
            "p_within_channel": inside,
            "n_within_channel": size,
        }
    replay = [r["replay_percentile"] for r in rows if r["replay_percentile"] is not None]
    result["replay_vs_chance"] = {
        "n": len(replay),
        "median": statistics.median(replay) if replay else None,
        "above_80th": sum(v >= 0.8 for v in replay),
        "p_sign_test_vs_half": sign_test_p(replay, 0.5),
    }
    return result


def distinct(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One row per edit: the same clip posted twice counts once (the most viewed stays)."""

    def same(a: dict[str, Any], b: dict[str, Any]) -> bool:
        x, y = a["segments"], b["segments"]
        return (
            a["episode_id"] == b["episode_id"]
            and len(x) == len(y)
            and all(
                abs(p["source_start"] - q["source_start"]) < 1
                and abs(p["source_end"] - q["source_end"]) < 1
                for p, q in zip(x, y, strict=True)
            )
        )

    kept: list[dict[str, Any]] = []
    for row in sorted(rows, key=lambda r: -(r.get("views") or 0)):
        if not any(same(row, other) for other in kept):
            kept.append(row)
    return kept


def shape(row: dict[str, Any]) -> str:
    """A coarse editing pattern: how it opens, how many places, how much it cuts."""
    f = row["features"]
    opening = "later line first" if f["end_first"] else "chronological"
    if not f["end_first"] and f["backward_jumps"]:
        opening = "reordered"
    cuts = "no cut" if f["jumps"] == 0 else "1-2 cuts" if f["jumps"] <= 2 else "3+ cuts"
    return f"{opening} / {'several moments' if f['moments'] > 1 else 'one moment'} / {cuts}"


def _shared_source(a: dict[str, Any], b: dict[str, Any]) -> float:
    """Share of the shorter clip's source seconds also used by the other clip."""

    def seconds(row: dict[str, Any]) -> set[int]:
        return {
            t
            for s in row["segments"]
            for t in range(int(s["source_start"]), int(s["source_end"]) + 1)
        }

    x, y = seconds(a), seconds(b)
    return len(x & y) / min(len(x), len(y)) if x and y else 0.0


def same_episode(rows: list[dict[str, Any]], shared_limit: float = 0.3) -> dict[str, Any]:
    """Are two Shorts of one episode built differently, and from different moments?"""

    def share(pairs: list[tuple[dict[str, Any], dict[str, Any]]]) -> dict[str, Any]:
        differ = sum(shape(a) != shape(b) for a, b in pairs)
        return {"pairs": len(pairs), "different_shape": differ}

    pairs = list(combinations(rows, 2))
    siblings = [(a, b) for a, b in pairs if a["episode_id"] == b["episode_id"]]
    return {
        "same_episode": {
            **share(siblings),
            "share_a_moment": sum(_shared_source(a, b) >= shared_limit for a, b in siblings),
            "episodes": len({a["episode_id"] for a, _ in siblings}),
        },
        "same_channel_other_episode": share(
            [
                (a, b)
                for a, b in pairs
                if a["channel_id"] == b["channel_id"] and a["episode_id"] != b["episode_id"]
            ]
        ),
        "other_channels": share([p for p in pairs if p[0]["channel_id"] != p[1]["channel_id"]]),
    }
