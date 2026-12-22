"""Which long episode was this Short cut from? Candidate links only (pure functions).

Two signals: a YouTube link in the Short's description, or a long video of the same
channel published close to the Short that shares rare title words with it (a guest name,
a topic). A candidate is never trusted: the word alignment accepts or refuses the pair.
"""

from __future__ import annotations

import datetime as dt
import math
import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Any

_LINK = re.compile(
    r"(?:youtu\.be/|youtube\.com/(?:watch\?(?:[^\s#]*?&)?v=|live/|embed/))([\w-]{11})(?![\w-])"
)
_STOP = frozenset(
    "les des une que qui pour dans sur avec pas est son ses mes tes nos vos ton mon sont aux par "
    "plus tout tous fait comment pourquoi quand avoir etre elle ils nous vous leur cette ces mais "
    "podcast shorts short extrait episode clip video interview the and you for".split()
)


@dataclass(frozen=True)
class EpisodeLink:
    short_id: str
    episode_id: str
    method: str  # "description" or "title"
    strength: float
    days_apart: float


def linked_ids(description: str, own_id: str = "") -> list[str]:
    """YouTube video ids linked in a description, in order, without Shorts links."""
    return [i for i in dict.fromkeys(_LINK.findall(description or "")) if i != own_id]


def title_words(text: str) -> set[str]:
    folded = unicodedata.normalize("NFKD", (text or "").casefold())
    folded = "".join(c for c in folded if not unicodedata.combining(c))
    return {w for w in re.findall(r"[a-z0-9]{3,}", folded) if w not in _STOP}


def _days(a: str, b: str) -> float:
    def ts(iso: str) -> float:
        return dt.datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()

    return (ts(a) - ts(b)) / 86_400


def candidate_links(
    shorts: list[dict[str, Any]],
    videos: dict[str, dict[str, Any]],
    *,
    min_episode_s: float = 480,
    max_days: float = 45,
    min_title_strength: float = 0.25,
    per_short: int = 2,
) -> list[EpisodeLink]:
    """At most ``per_short`` candidates for each Short, best first.

    Title strength is a share of title weight (inverse document frequency inside the
    channel, so a show's recurring words weigh little): the Short's title found in the
    episode's title, or the episode's title found in the Short's title, tags and first
    lines (a guest is often named only there). Description links come first, at 1.
    """
    episodes: dict[str, list[dict[str, Any]]] = defaultdict(list)
    titles: dict[str, list[set[str]]] = defaultdict(list)
    for video in videos.values():
        titles[video["channel_id"]].append(title_words(video["title"]))
        if video["duration_s"] >= min_episode_s:
            episodes[video["channel_id"]].append(video)
    frequency = {c: Counter(w for t in ts for w in t) for c, ts in titles.items()}
    result: list[EpisodeLink] = []
    for short in shorts:
        found: list[EpisodeLink] = []
        for target in linked_ids(short.get("description", ""), short["video_id"]):
            episode = videos.get(target)
            if episode and episode["duration_s"] >= min_episode_s:
                gap = _days(short["published_at"], episode["published_at"])
                found.append(EpisodeLink(short["video_id"], target, "description", 1.0, gap))
        channel = short["channel_id"]
        total = len(titles[channel]) + 1
        counts = frequency.get(channel, Counter())

        def weight(words: set[str], total: int = total, counts: Counter = counts) -> float:
            return sum(math.log(total / max(counts[w], 1)) for w in words)

        words = title_words(short["title"])
        around = words | title_words(
            " ".join([*short.get("tags", []), short.get("description", "")[:300]])
        )
        scored = []
        for episode in episodes.get(channel, []):
            gap = _days(short["published_at"], episode["published_at"])
            if abs(gap) > max_days:
                continue
            target_words = title_words(episode["title"])
            strength = max(
                weight(words & target_words) / (weight(words) or 1.0),
                weight(around & target_words) / (weight(target_words) or 1.0),
            )
            if strength >= min_title_strength:
                scored.append(
                    EpisodeLink(short["video_id"], episode["video_id"], "title", strength, gap)
                )
        scored.sort(key=lambda link: (-link.strength, abs(link.days_apart), link.episode_id))
        known = {link.episode_id for link in found}
        found += [link for link in scored if link.episode_id not in known]
        result += found[:per_short]
    return result
