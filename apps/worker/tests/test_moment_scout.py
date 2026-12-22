"""Scouting the moments of an episode: strict parsing, variety, replay hints."""

import json

import pytest
from montage_story import EPISODE, talk

from app.models import AudienceHeatmap
from app.pipeline import moment_scout as scout
from app.pipeline.clauses import build_clauses
from app.pipeline.editorial import USER_SUFFIX
from app.providers.base import LLMCallResult

# Twenty minutes of talk so that the replay curve has room: 408 sentences.
UNITS = build_clauses(talk(EPISODE * 34))


def raw(first, last, *, kind="histoire", stop=7, **more):
    return {"from": f"U{first:04d}", "to": f"U{last:04d}", "type": kind, "stop": stop,
            "question": f"Que se passe-t-il en {first} ?", "why": "On veut la fin.", **more}


def parse(*moments, heatmap=None):
    return scout.parse_moments({"moments": list(moments)}, UNITS, heatmap=heatmap)


def curve(*hot):
    """A flat replay curve in 10 s buckets, with the buckets of ``hot`` seconds high."""
    length = int(UNITS[-1].end // 10) + 1
    return AudienceHeatmap.from_points([
        {"start_time": i * 10, "end_time": i * 10 + 10,
         "value": 1.0 if any(i * 10 <= t < i * 10 + 10 for t in hot) else 0.1 + i / 10_000}
        for i in range(length)
    ])


def test_a_moment_keeps_what_the_editor_needs():
    moment, = parse(raw(20, 24, kind="Argent", reveal="U0023", screen="Un écran de caisse",
                        links=[{"from": "U0040", "to": "U0041"}, {"from": "U0021", "to": "U0022"},
                               {"from": "nope", "to": "U0050"}]))
    assert (moment.first, moment.last, moment.kind, moment.reveal) == (19, 23, "argent", 22)
    # A link inside the moment, or to an unknown clause, is no link.
    assert moment.links == ((39, 40),)
    assert moment.record()["from"] == "U0020" and moment.record()["links"] == [["U0040", "U0041"]]


@pytest.mark.parametrize("bad", [
    raw(20, 999), raw(24, 20), {**raw(20, 24), "stop": "9"}, {**raw(20, 24), "stop": True},
    raw(20, 20 + 60),              # three minutes: not a moment
    "not a moment", {"from": "U0020"},
])
def test_an_unusable_moment_is_dropped_alone(bad):
    kept = parse(bad, raw(30, 33))
    assert [(m.first, m.rank) for m in kept] == [(29, 0)]


def test_an_unknown_kind_or_a_wild_mark_does_not_break_the_ranking():
    moment, = parse(raw(20, 24, kind="n'importe quoi", stop=42, reveal="U0090"))
    assert (moment.kind, moment.stop, moment.reveal) == ("histoire", 10, None)


def test_a_bare_list_is_read_too():
    assert len(scout.parse_moments([raw(20, 24)], UNITS)) == 1
    assert scout.parse_moments("nothing", UNITS) == []


def test_the_strongest_moments_come_first_and_never_twice():
    moments = parse(raw(10, 14, stop=5), raw(50, 54, stop=9), raw(52, 57, stop=8),
                    raw(90, 94, stop=6))
    picked = scout.pick_moments(moments, UNITS, wanted=4)
    # U0052-57 shares most of U0050-54: same clip, the stronger one stays.
    assert [(m.first + 1, m.rank) for m in picked] == [(50, 0), (90, 1), (10, 2)]


def test_at_most_two_moments_of_a_kind_unless_nothing_else_is_left():
    moments = parse(*(raw(10 * i, 10 * i + 4, kind="argent", stop=9) for i in range(1, 4)),
                    raw(80, 84, kind="humour", stop=5))
    assert [m.kind for m in scout.pick_moments(moments, UNITS, wanted=3)] == [
        "argent", "argent", "humour"]
    assert [m.kind for m in scout.pick_moments(moments, UNITS, wanted=4)] == [
        "argent", "argent", "humour", "argent"]


def test_what_views_say_only_settles_a_tie_and_self_promotion_is_never_used():
    moments = parse(raw(10, 14, kind="conseil", stop=7), raw(20, 24, kind="promo", stop=10),
                    raw(30, 34, kind="conflit", stop=7), raw(40, 44, kind="conseil", stop=8))
    assert [(m.kind, m.stop) for m in scout.pick_moments(moments, UNITS, wanted=4)] == [
        ("conseil", 8), ("conflit", 7), ("conseil", 7)]


def test_what_people_replay_weighs_a_little_and_never_at_the_very_start():
    hot = UNITS[99].start + 1
    heatmap = curve(5, hot)
    replayed, ignored, start = parse(raw(98, 102, stop=6), raw(200, 204, stop=7),
                                     raw(1, 5, stop=6), heatmap=heatmap)
    assert replayed.replayed >= 95 and replayed.strength == 7.5
    assert ignored.strength == 7
    # Everyone replays the first seconds of a video, whatever they show.
    assert start.replayed is None and start.strength == 6
    assert scout.pick_moments([ignored, replayed], UNITS, wanted=1)[0].first == 97


def test_the_model_sees_the_replay_marks_only_when_the_platform_gives_them():
    lines = scout.episode_lines(UNITS, curve(UNITS[99].start + 1)).splitlines()
    assert "▲▲" in lines[99] and "▲" not in lines[0]
    assert "▲" not in scout.episode_lines(UNITS)
    assert "▲" in scout.scout_system_prompt("fr", replayed=True)
    assert "▲" not in scout.scout_system_prompt("fr")
    assert "{" not in scout.scout_system_prompt("fr").replace('{"', "").replace("[{", "")


async def test_the_scout_reads_clause_ids_and_what_is_already_used():
    seen = {}

    class Provider:
        async def chat_json(self, **kwargs):
            seen.update(kwargs)
            return LLMCallResult(payload={"moments": []}, tokens_in=1, tokens_out=1, model="m")

    await scout.call_scout(Provider(), "scout-model", brief={"audience": "commerçants"},
                           units=UNITS[:30], language="fr", already_used=[(2, 4)])
    request = json.loads(seen["user"].removesuffix(USER_SUFFIX))
    assert request["already_used_look_elsewhere"] == [["U0003", "U0005"]]
    assert request["episode"].startswith("U0001 [0.0-2.9] On a ouvert la boutique seuls.")
    assert seen["model"] == "scout-model" and seen["max_tokens"] == scout.SCOUT_MAX_TOKENS
