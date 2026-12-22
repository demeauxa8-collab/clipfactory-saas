"""The reading order of a bounded study: which Shorts and episodes to ask for next.

Requests are scarce. Shorts of an episode already read come first (they also show how
one episode is cut in different ways), then the channels with the largest Shorts, in
turn. A channel whose links keep failing the alignment is left alone.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from .episodes import EpisodeLink


@dataclass
class _Channel:
    accepted: dict[str, int] = field(default_factory=lambda: {"top": 0, "bottom": 0})
    failures: int = 0


class PairQueue:
    def __init__(
        self,
        rows: dict[str, dict[str, Any]],
        links: list[EpisodeLink],
        *,
        per_channel: int = 6,
        max_failures: int = 2,
    ) -> None:
        self._rows = rows
        self._per_channel = per_channel
        self._max_failures = max_failures
        self._links: dict[str, list[EpisodeLink]] = defaultdict(list)
        for link in links:
            if rows[link.short_id]["tier"] in ("top", "bottom"):
                self._links[link.short_id].append(link)
        self._channels: dict[str, _Channel] = defaultdict(_Channel)
        self._episodes: set[str] = set()
        self._tried: set[tuple[str, str]] = set()
        self._done: set[str] = set()
        self.totals = {"top": 0, "bottom": 0}
        self.turns: dict[str, int] = defaultdict(int)
        shared: dict[str, set[str]] = defaultdict(set)
        for short, options in self._links.items():
            for link in options:
                shared[link.episode_id].add(short)
        self._audience: dict[str, int] = defaultdict(int)
        for row in rows.values():
            size = int(2 * math.log10(max(row.get("views") or 1, 1)))
            channel = row["channel_id"]
            self._audience[channel] = max(self._audience[channel], size)
        self._shared = {k: len(v) for k, v in shared.items()}

    def next(self) -> EpisodeLink | None:
        """The most useful untried pair, keeping both tiers within three of each other."""
        best = None
        for short, options in self._links.items():
            if short in self._done:
                continue
            row = self._rows[short]
            state = self._channels[row["channel_id"]]
            half = (self._per_channel + 1) // 2
            if (
                sum(state.accepted.values()) >= self._per_channel
                or state.accepted[row["tier"]] >= half
                or (state.failures >= self._max_failures and not sum(state.accepted.values()))
                or state.failures >= 2 * self._max_failures
            ):
                continue
            other = "bottom" if row["tier"] == "top" else "top"
            for link in options:
                if (link.short_id, link.episode_id) in self._tried:
                    continue
                key = (
                    self.totals[row["tier"]] - self.totals[other] >= 3,
                    link.episode_id not in self._episodes,
                    -self._audience[row["channel_id"]],
                    self.turns[row["channel_id"]],
                    self.totals[row["tier"]] > self.totals[other],
                    -link.strength,
                    -self._shared[link.episode_id],
                    -abs(row["score_quantile"] - 0.5),
                    link.short_id,
                )
                if best is None or key < best[0]:
                    best = (key, link)
        return best[1] if best else None

    def report(self, link: EpisodeLink, accepted: bool, *, readable: bool = True) -> None:
        row = self._rows[link.short_id]
        state = self._channels[row["channel_id"]]
        self._tried.add((link.short_id, link.episode_id))
        self.turns[row["channel_id"]] += 1
        if readable:
            self._episodes.add(link.episode_id)
        if accepted:
            self._done.add(link.short_id)
            state.accepted[row["tier"]] += 1
            self.totals[row["tier"]] += 1
        else:
            state.failures += 1
