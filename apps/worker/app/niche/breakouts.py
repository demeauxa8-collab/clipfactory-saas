"""Which Shorts broke through, compared with what their own channel usually does.

Arithmetic on YouTube's official figures: no request and no model. "N times its channel's
normal" is a calculation of ClipFactory and must be shown as such, never as a YouTube figure.
"""

from __future__ import annotations

import random
import re
import statistics
from collections import Counter, defaultdict
from collections.abc import Iterable
from datetime import datetime, timedelta
from math import comb
from typing import NamedTuple

# Older successes no longer say what works today.
PERIOD = timedelta(days=90)
# A Short is compared with those its channel published around the same time.
COMPARED_WITHIN = timedelta(days=60)
# Younger, its views are still coming in.
MIN_AGE = timedelta(days=3)
# With fewer, the median is an accident.
MIN_COMPARED = 8
# Below, YouTube's first audience is enough to make any Short look like a breakout.
MIN_NORMAL_VIEWS = 300
BREAKOUT = 3.0
# What the breakouts of a channel are compared with.
ORDINARY = 1.5


class Short(NamedTuple):
    id: str
    channel_id: str
    channel: str
    title: str
    description: str
    published_at: datetime
    seconds: int
    views: int
    likes: int | None
    comments: int | None
    sponsored: bool


class Measured(NamedTuple):
    short: Short
    normal: float
    # How many other Shorts of the channel the normal was computed on.
    compared: int

    @property
    def times(self) -> float:
        return self.short.views / self.normal


def measure(shorts: Iterable[Short], now: datetime) -> list[Measured]:
    """The recent Shorts that can be compared with their own channel, strongest first."""
    channels = defaultdict(list)
    for short in shorts:
        if now - short.published_at >= MIN_AGE:
            channels[short.channel_id].append(short)
    measured = []
    for own in channels.values():
        for short in own:
            if now - short.published_at > PERIOD:
                continue
            others = [
                other.views
                for other in own
                if other.id != short.id
                and not other.sponsored
                and abs(other.published_at - short.published_at) <= COMPARED_WITHIN
            ]
            if len(others) < MIN_COMPARED:
                continue
            normal = statistics.median(others)
            if normal >= MIN_NORMAL_VIEWS:
                measured.append(Measured(short, normal, len(others)))
    return sorted(measured, key=lambda m: m.times, reverse=True)


def breakouts(measured: list[Measured], min_views: int) -> list[Measured]:
    return [m for m in measured if m.times >= BREAKOUT and m.short.views >= min_views]


_HASHTAG = re.compile(r"#\S+")


def strongest(found: Iterable[Measured], *, per_channel: int, limit: int) -> list[Measured]:
    """A few per channel, and a title once: creators publish the same clip again."""
    kept, channels, titles = [], Counter(), set()
    for m in found:
        title = " ".join(re.findall(r"\w+", _HASHTAG.sub(" ", m.short.title).casefold()))
        if channels[m.short.channel_id] >= per_channel or (title and title in titles):
            continue
        channels[m.short.channel_id] += 1
        titles.add(title)
        kept.append(m)
        if len(kept) == limit:
            break
    return kept


# What a breakout may share with the others, readable without a model.
_TRAITS = ("under_40s", "number", "question", "emoji", "capitals")
# The title YouTube gives when the creator writes none: the date.
_DEFAULT_TITLE = re.compile(r"\W*(?:\d{1,2}(?:er)? \w+|\w+ \d{1,2},?) \d{4}\W*")
_EMOJI = re.compile("[\U0001f300-\U0001faff\u2600-\u27bf]")
# Our own study, December 2026: 3,020 pairs of a breakout and an ordinary Short of a same
# channel, 338 French channels. Among the pairs where only one has the trait, share won by
# that one, 95 % interval, number of those pairs. 0.5 means no effect.
_STUDY = {
    "under_40s": (0.66, 0.62, 0.71, 824),
    "number": (0.52, 0.47, 0.56, 836),
    "question": (0.49, 0.45, 0.54, 581),
    "emoji": (0.56, 0.51, 0.62, 492),
    "capitals": (0.55, 0.48, 0.61, 244),
    # Announcing or selling something. Code cannot read it in a title: the study alone says it.
    "promotion": (0.38, 0.32, 0.43, 389),
}
# Each trait is one more chance of a false discovery: 95 % must hold for all of them together.
INTERVAL_LEVEL = 1 - 0.05 / len(_TRAITS)
# Fewer channels speak for themselves, not for a niche.
MIN_CHANNELS = 8
_SHUFFLES = 4000


def _traits(short: Short) -> dict[str, bool]:
    title = _HASHTAG.sub(" ", short.title)
    return {
        "under_40s": short.seconds < 40,
        "number": bool(re.search(r"\d", title)) and not _DEFAULT_TITLE.fullmatch(title),
        "question": "?" in title,
        "emoji": bool(_EMOJI.search(title)),
        "capitals": any(len(w) >= 4 and w.isupper() for w in re.findall(r"[^\W\d_]+", title)),
    }


class _Channel(NamedTuple):
    """Breakouts and ordinary Shorts of a channel, and how many of each have the trait."""

    strong: int
    strong_with: int
    ordinary: int
    ordinary_with: int


def _share(channels: Iterable[_Channel]) -> float | None:
    """Take a channel, then one of its breakouts and one of its ordinary Shorts.

    When only one of the two has the trait, how often is it the breakout? Every channel weighs
    the same, however many Shorts it publishes, and is only compared with itself.
    """
    won = lost = 0.0
    for c in channels:
        strong, ordinary = c.strong_with / c.strong, c.ordinary_with / c.ordinary
        won += strong * (1 - ordinary)
        lost += (1 - strong) * ordinary
    return won / (won + lost) if won + lost else None


def _by_chance(channels: list[_Channel]) -> list[float]:
    """The shares obtained when the breakouts of each channel are drawn at random in it."""
    rng = random.Random(0)
    draws = []
    for c in channels:
        having = c.strong_with + c.ordinary_with
        possible = range(max(0, having - c.ordinary), min(having, c.strong) + 1)
        weights = [comb(c.strong, k) * comb(c.ordinary, having - k) for k in possible]
        draws.append(
            [
                c._replace(strong_with=k, ordinary_with=having - k)
                for k in rng.choices(possible, weights, k=_SHUFFLES)
            ]
        )
    shares = (_share(drawn) for drawn in zip(*draws, strict=True))
    return sorted(share for share in shares if share is not None)


def _interval(
    channels: list[_Channel], share: float, study: tuple | None
) -> tuple[float, float, bool]:
    """Bounds of the share, and whether it is more than chance."""
    chance = _by_chance(channels)
    tail = round((1 - INTERVAL_LEVEL) / 2 * len(chance))
    low, high = share + 0.5 - chance[-1 - tail], share + 0.5 - chance[tail]
    proven = len(channels) >= MIN_CHANNELS and not low <= 0.5 <= high
    if proven and study:
        # A surprise must survive a larger study: both shares are averaged, each weighing
        # according to its precision.
        bell = statistics.NormalDist()
        here = 1 / statistics.pstdev(chance) ** 2
        there = (2 * bell.inv_cdf(0.975) / (study[2] - study[1])) ** 2
        together = (share * here + study[0] * there) / (here + there)
        margin = bell.inv_cdf((1 + INTERVAL_LEVEL) / 2) / (here + there) ** 0.5
        proven = abs(together - 0.5) > margin and (together > 0.5) == (share > 0.5)
    return round(max(low, 0), 3), round(min(high, 1), 3), proven


def in_common(measured: list[Measured], min_views: int, lang: str) -> list[dict]:
    """What the breakouts share, measured inside each channel and never between channels.

    "proven" needs two things: chance alone does not give this share here, and it still does
    not once these Shorts are added to those of our study.
    """
    strong, ordinary = defaultdict(list), defaultdict(list)
    settled = [m for m in measured if not m.short.sponsored]
    for m in breakouts(settled, min_views):
        strong[m.short.channel_id].append(_traits(m.short))
    for m in settled:
        if m.times <= ORDINARY:
            ordinary[m.short.channel_id].append(_traits(m.short))
    both = [c for c in strong if c in ordinary]
    rows = []
    # The study is about French channels only.
    for trait in _STUDY if lang == "fr" else _TRAITS:
        study = _STUDY[trait] if lang == "fr" else None
        channels = [
            _Channel(
                len(strong[c]),
                sum(traits[trait] for traits in strong[c]),
                len(ordinary[c]),
                sum(traits[trait] for traits in ordinary[c]),
            )
            for c in (both if trait in _TRAITS else [])
        ]
        share = _share(channels)
        low, high, proven = None, None, False
        if share is not None:
            low, high, proven = _interval(channels, share, study)
            share = round(share, 3)
        rows.append(
            {
                "trait": trait,
                "share": share,
                "low": low,
                "high": high,
                "channels": len(channels),
                "breakouts": sum(c.strong for c in channels),
                "ordinary": sum(c.ordinary for c in channels),
                "study": study and dict(zip(("share", "low", "high", "pairs"), study, strict=True)),
                "proven": proven,
            }
        )
    return rows
