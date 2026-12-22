"""A Short is compared with its own channel, never with a bigger one."""

from __future__ import annotations

import random
from datetime import UTC, datetime, timedelta

import pytest

from app.niche.breakouts import Short, breakouts, in_common, measure, strongest

NOW = datetime(2026, 12, 20, 12, tzinfo=UTC)


def short(number, *, channel="c", views=1000, days=10.0, title=None, seconds=60, **fields) -> Short:
    values = {
        "id": f"{channel}-{number}",
        "channel_id": channel,
        "channel": f"Chaîne {channel}",
        "title": title or f"Titre {'x' * number}",
        "description": "",
        "published_at": NOW - timedelta(days=days),
        "seconds": seconds,
        "views": views,
        "likes": None,
        "comments": None,
        "sponsored": False,
        **fields,
    }
    return Short(**values)


def usual(count=8, *, channel="c", views=1000, start=100, **fields) -> list[Short]:
    """What a channel usually does."""
    return [short(start + n, channel=channel, views=views, **fields) for n in range(count)]


def test_a_short_is_compared_with_the_median_of_the_others():
    own = [short(n, views=v) for n, v in enumerate([400, 600, 800, 1000, 1200, 1400, 1600, 90_000])]
    result = measure([*own, short(9, views=12_000)], NOW)
    found = next(m for m in result if m.short.id == "c-9")
    # The median of the eight others: neither its own views nor another breakout move it.
    assert (found.normal, found.compared) == (1100, 8)
    assert found.times == pytest.approx(12_000 / 1100)
    # Strongest first, whatever the raw views.
    assert [m.short.id for m in result][:2] == ["c-7", "c-9"]


def test_a_small_channel_that_breaks_through_beats_a_big_one():
    big = [*usual(channel="big", views=900_000), short(1, channel="big", views=1_800_000)]
    small = [*usual(channel="small", views=500), short(1, channel="small", views=30_000)]
    result = measure([*big, *small], NOW)
    assert result[0].short.channel_id == "small" and result[0].times == 60
    assert [m.short.id for m in breakouts(result, 5000)] == ["small-1"]


@pytest.mark.parametrize(
    "others,measured",
    [
        (usual(8), True),
        # Too few to know what is usual.
        (usual(7), False),
        # Published more than sixty days away from it.
        ([*usual(7), short(1, days=71)], False),
        ([*usual(7), short(1, days=69)], True),
        # Still collecting its views, or paid for: neither says what is usual.
        ([*usual(7), short(1, days=2.9)], False),
        ([*usual(7), short(1, sponsored=True)], False),
        # A channel that nobody watches: any Short would look like a breakout.
        (usual(8, views=299), False),
        (usual(8, views=300), True),
    ],
)
def test_what_is_needed_to_say_what_a_channel_usually_does(others, measured):
    result = measure([*others, short(0, views=9000, days=10)], NOW)
    assert ("c-0" in [m.short.id for m in result]) is measured


def test_only_recent_and_settled_shorts_are_measured():
    dates = {0: 2.9, 1: 3.1, 2: 89.9, 3: 90.1}
    ends = [*usual(8, days=20), *usual(8, days=80, start=200)]
    result = measure([*ends, *(short(n, days=d, views=9000) for n, d in dates.items())], NOW)
    assert {m.short.id for m in result} & {f"c-{n}" for n in dates} == {"c-1", "c-2"}


def test_a_breakout_is_strong_and_really_seen():
    result = measure([*usual(20, views=1000), short(1, views=2999), short(2, views=3000)], NOW)
    assert [m.short.id for m in breakouts(result, 0)] == ["c-2"]
    # YouTube shows every Short to a first audience: a few thousand views prove nothing.
    assert breakouts(result, 5000) == []


def test_ranking_takes_a_few_per_channel_and_a_title_once():
    found = []
    for n, channel in enumerate("abc"):
        found += usual(channel=channel)
        found += [
            short(i, channel=channel, views=10_000 * i + 1000 * n, title=f"Percée {channel}{i}")
            for i in range(1, 4)
        ]
    # The same clip published again, with other hashtags.
    found.append(short(9, channel="d", views=900_000, title="PERCÉE c3 #podcast #argent"))
    found += usual(channel="d")
    ranked = strongest(breakouts(measure(found, NOW), 5000), per_channel=2, limit=6)
    assert [m.short.id for m in ranked] == ["d-9", "b-3", "a-3", "c-2", "b-2", "a-2"]
    assert strongest(breakouts(measure(found, NOW), 5000), per_channel=2, limit=1) == ranked[:1]


def niche(channels, *, breakout, ordinary, per_channel=4) -> list[Short]:
    """Channels where breakouts and ordinary Shorts have a trait with these probabilities."""
    rng = random.Random(7)
    shorts = []
    for c in range(channels):
        for n in range(per_channel):
            seconds = 30 if rng.random() < breakout else 60
            shorts.append(short(n, channel=f"c{c}", views=50_000, seconds=seconds))
        for n in range(20):
            seconds = 30 if rng.random() < ordinary else 60
            shorts.append(short(50 + n, channel=f"c{c}", views=1000 + n, seconds=seconds))
    return shorts


def trait(rows, name):
    return next(row for row in rows if row["trait"] == name)


def test_a_real_difference_inside_the_channels_is_proven():
    rows = in_common(measure(niche(30, breakout=0.75, ordinary=0.4), NOW), 5000, "fr")
    row = trait(rows, "under_40s")
    assert row["proven"] and 0.5 < row["low"] < row["share"] < row["high"] <= 1
    assert (row["channels"], row["breakouts"], row["ordinary"]) == (30, 120, 600)
    assert row["study"] == {"share": 0.66, "low": 0.62, "high": 0.71, "pairs": 824}
    # The same data always gives the same answer.
    assert rows == in_common(measure(niche(30, breakout=0.75, ordinary=0.4), NOW), 5000, "fr")


def test_no_difference_is_not_proven():
    rows = in_common(measure(niche(30, breakout=0.5, ordinary=0.5), NOW), 5000, "fr")
    row = trait(rows, "under_40s")
    assert not row["proven"] and row["low"] < 0.5 < row["high"]


def test_channels_that_differ_from_each_other_prove_nothing():
    # Channels of short videos that break through often, next to channels of long ones that
    # rarely do: pooled, short videos seem to win. Inside each channel, nothing differs.
    shorts = []
    for c in range(24):
        seconds, count = (30, 9) if c % 2 else (90, 1)
        shorts += usual(20, channel=f"c{c}", seconds=seconds)
        shorts += [
            short(n, channel=f"c{c}", views=50_000, seconds=seconds) for n in range(count)
        ]
    row = trait(in_common(measure(shorts, NOW), 5000, "fr"), "under_40s")
    assert row["share"] is None and not row["proven"]


def test_one_prolific_channel_does_not_speak_for_the_niche():
    shorts = [s for s in niche(12, breakout=0.5, ordinary=0.5) if s.channel_id != "c0"]
    # Its fifteen breakouts all have the trait, and none of its ordinary Shorts.
    shorts += usual(20, channel="c0", seconds=60)
    shorts += [short(n, channel="c0", views=50_000, seconds=30) for n in range(15)]
    row = trait(in_common(measure(shorts, NOW), 5000, "fr"), "under_40s")
    assert not row["proven"]


def test_a_few_channels_are_not_a_niche():
    rows = in_common(measure(niche(7, breakout=1, ordinary=0), NOW), 5000, "fr")
    assert trait(rows, "under_40s")["share"] == 1 and not trait(rows, "under_40s")["proven"]
    rows = in_common(measure(niche(8, breakout=1, ordinary=0), NOW), 5000, "fr")
    assert trait(rows, "under_40s")["proven"]
    assert all(row["share"] is None for row in in_common([], 5000, "fr"))


def test_a_surprise_that_a_larger_study_contradicts_is_not_proven():
    # Same figures, two traits: our study found the first one and saw no effect of the second.
    shorts = niche(24, breakout=0.5, ordinary=0.3)
    named = [s._replace(title="7 leçons" if s.seconds == 30 else "Des leçons") for s in shorts]
    rows = in_common(measure(named, NOW), 5000, "fr")
    length, number = trait(rows, "under_40s"), trait(rows, "number")
    assert (length["share"], length["low"]) == (number["share"], number["low"])
    assert number["low"] > 0.5 and length["proven"] and not number["proven"]
    # The study is about French channels: elsewhere, only this niche speaks.
    rows = in_common(measure(named, NOW), 5000, "en")
    assert trait(rows, "number")["proven"] and trait(rows, "number")["study"] is None


@pytest.mark.parametrize(
    "title,traits",
    [
        ("À 17 ans, il vend sa boîte", {"number"}),
        # A number in a hashtag, or the date YouTube writes when there is no title.
        ("Il vend sa boîte #top10", set()),
        ("29 novembre 2026", set()),
        ("November 29, 2026", set()),
        ("Pourquoi 3 associés ?", {"number", "question"}),
        ("Il a TOUT perdu 😱", {"capitals", "emoji"}),
        ("L'IA et la TVA", set()),
    ],
)
def test_traits_of_a_title(title, traits):
    shorts = []
    for c in range(8):
        shorts += [
            *usual(20, channel=f"c{c}", title="Un titre simple"),
            short(1, channel=f"c{c}", views=50_000, title=title),
        ]
    rows = in_common(measure(shorts, NOW), 5000, "fr")
    assert {row["trait"] for row in rows if row["share"] == 1} == traits


def test_what_only_the_study_measured_is_said_as_such():
    row = trait(in_common([], 5000, "fr"), "promotion")
    assert row["share"] is None and not row["proven"] and row["study"]["share"] == 0.38
    assert "promotion" not in [r["trait"] for r in in_common([], 5000, "en")]
