"""Performance metrics and the top / contrast selection per niche. Pure functions."""

from __future__ import annotations

import datetime as dt
import math
import statistics
from collections import defaultdict
from dataclasses import dataclass
from typing import Any

from .discovery import is_french

DAY_S = 86_400


@dataclass(frozen=True)
class Eligibility:
    min_age_days: float = 14
    max_age_days: float = 548
    min_duration_s: float = 15
    max_duration_s: float = 90
    language: str = "fr"


def _ts(iso: str) -> float:
    return dt.datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


def _folded(text: str) -> str:
    import unicodedata

    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def on_topic(row: dict[str, Any], keywords: list[str]) -> bool:
    """Any niche keyword in the title, the tags or the start of the description."""
    haystack = _folded(
        " ".join(
            [row.get("title", ""), " ".join(row.get("tags", [])), row.get("description", "")[:500]]
        )
    )
    return any(_folded(k) in haystack for k in keywords)


def primary_niche(
    row: dict[str, Any],
    niche_order: list[str],
    keywords: dict[str, list[str]] | None = None,
) -> str | None:
    """A video discovered by several niches belongs to the first one in priority order.

    Search results are on topic by construction. A video met while scrolling an account
    counts for the niche only if it carries one of the niche keywords: accounts also
    post off-topic content.
    """
    for niche in niche_order:
        origins = {origin for n, origin in row.get("discovered", []) if n == niche}
        if not origins:
            continue
        if any(o.startswith("search") for o in origins):
            return niche
        if keywords is None or on_topic(row, keywords.get(niche, [])):
            return niche
    return None


def rejection(row: dict[str, Any], as_of_ts: float, rules: Eligibility) -> str | None:
    width, height = row.get("embed_width"), row.get("embed_height")
    if not width or not height or height <= width:
        return "not_vertical"
    if not rules.min_duration_s <= row["duration_s"] <= rules.max_duration_s:
        return "duration"
    age = (as_of_ts - _ts(row["published_at"])) / DAY_S
    if not rules.min_age_days <= age <= rules.max_age_days:
        return "age"
    if rules.language == "fr" and not is_french(
        row.get("audio_language"), row["title"], row.get("description", "")
    ):
        return "language"
    return None


def _percentiles(values: list[float]) -> list[float]:
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2
        i = j + 1
    top = max(len(values) - 1, 1)
    return [r / top for r in ranks]


def score_rows(
    rows: list[dict[str, Any]],
    as_of_ts: float,
    rules: Eligibility,
    niche_order: list[str],
    keywords: dict[str, list[str]] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Eligible rows with metrics and a [0, 1] score, ranked within their niche.

    Score = mean percentile, inside the niche, of log10 views/day since publication,
    log10 views per subscriber and log10 of views/day over the median views/day of the
    same channel's eligible shorts (only when that channel has three or more).
    """
    rejected: dict[str, int] = defaultdict(int)
    kept = []
    for row in rows:
        niche = primary_niche(row, niche_order, keywords)
        if niche is None:
            rejected["no_niche"] += 1
            continue
        reason = rejection(row, as_of_ts, rules)
        if reason:
            rejected[reason] += 1
            continue
        age = (as_of_ts - _ts(row["published_at"])) / DAY_S
        kept.append(
            {
                **row,
                "niche": niche,
                "age_days": age,
                "views_per_day": row["views"] / max(age, 1.0),
                "views_per_subscriber": (
                    row["views"] / row["subscribers"] if row.get("subscribers") else None
                ),
            }
        )
    by_channel: dict[str, list[float]] = defaultdict(list)
    for row in kept:
        by_channel[row["channel_id"]].append(row["views_per_day"])
    for row in kept:
        peers = by_channel[row["channel_id"]]
        row["channel_outlier"] = (
            (row["views_per_day"] + 1) / (statistics.median(peers) + 1) if len(peers) >= 3 else None
        )
    for niche in niche_order:
        members = [r for r in kept if r["niche"] == niche]
        sums = [0.0] * len(members)
        counts = [0] * len(members)
        for key, floor in (
            ("views_per_day", 1.0),
            ("views_per_subscriber", 1e-4),
            ("channel_outlier", 1e-4),
        ):
            present = [i for i, r in enumerate(members) if r[key] is not None]
            if not present:
                continue
            values = [math.log10(members[i][key] + floor) for i in present]
            for i, p in zip(present, _percentiles(values), strict=True):
                sums[i] += p
                counts[i] += 1
        for i, row in enumerate(members):
            row["score"] = sums[i] / counts[i] if counts[i] else 0.0
    kept.sort(key=lambda r: (r["niche"], -r["score"], -r["views_per_day"], r["video_id"]))
    return kept, dict(rejected)


def select_niche(
    scored: list[dict[str, Any]],
    niche: str,
    *,
    top_n: int,
    bottom_n: int,
    per_channel_cap: int = 2,
    bottom_min_subscribers: int = 1000,
    bottom_min_age_days: float = 21,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Best ``top_n`` and worst ``bottom_n`` of one niche, at most ``per_channel_cap``
    per channel. The contrast group only keeps channels with an audience and videos
    old enough to have been distributed: a flop there says something."""
    rows = [r for r in scored if r["niche"] == niche]
    top: list[dict[str, Any]] = []
    seen: dict[str, int] = defaultdict(int)
    for row in rows:
        if len(top) == top_n:
            break
        if seen[row["channel_id"]] < per_channel_cap:
            top.append(row)
            seen[row["channel_id"]] += 1
    taken = {r["video_id"] for r in top}
    bottom: list[dict[str, Any]] = []
    seen_bottom: dict[str, int] = defaultdict(int)
    for row in reversed(rows):
        if len(bottom) == bottom_n:
            break
        if (
            row["video_id"] in taken
            or (row.get("subscribers") or 0) < bottom_min_subscribers
            or row["age_days"] < bottom_min_age_days
            or seen_bottom[row["channel_id"]] >= per_channel_cap
        ):
            continue
        bottom.append(row)
        seen_bottom[row["channel_id"]] += 1
    return top, bottom


def with_terciles(scored: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each row with its score's place in the niche: top, middle or bottom third."""
    by_niche: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in scored:
        by_niche[row["niche"]].append(row)
    result = []
    for members in by_niche.values():
        for row, place in zip(members, _percentiles([r["score"] for r in members]), strict=True):
            tier = "top" if place >= 2 / 3 else "bottom" if place <= 1 / 3 else "middle"
            result.append({**row, "score_quantile": place, "tier": tier})
    return result
