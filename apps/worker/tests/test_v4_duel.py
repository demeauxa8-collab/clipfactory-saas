"""The blind tournament: who meets whom, and what a judge's answer is worth. No model call."""

import asyncio
import random
import re

from app.pipeline.v4 import duel


def fought(*results, names=None):
    duels = [duel.Duel(a, b, a, sure, "") for a, b, sure in results]
    return duel.Board(names or sorted({n for a, b, _ in results for n in (a, b)}), duels)


def test_beating_the_strong_is_worth_more_than_beating_the_weak():
    board = fought(("a", "b", 4), ("b", "c", 4), ("c", "d", 4))
    assert [name for name, _ in board.ranked()] == ["a", "b", "c", "d"]


def test_a_judge_who_hesitates_moves_the_board_less():
    sure, unsure = fought(("a", "b", 5)).strengths(), fought(("a", "b", 1)).strengths()
    assert sure["a"] > unsure["a"] > 0


def test_a_pair_never_meets_twice():
    board, rng, met = duel.Board(list("abcdef")), random.Random(1), set()
    for _ in range(5):
        for a, b in duel.next_round(board, rng):
            assert frozenset((a, b)) not in met
            met.add(frozenset((a, b)))
            board.duels.append(duel.Duel(a, b, min(a, b), 3, ""))
    assert len(met) >= 12


def test_clips_that_are_known_well_enough_stop_playing():
    board = duel.Board(list("abcdef"))
    pairs = duel.next_round(board, random.Random(1), among={"a", "b", "c", "d"})
    assert {n for pair in pairs for n in pair} == set("abcd")


def test_an_unreadable_line_is_a_duel_that_did_not_take_place():
    pairs = [("a", "b"), ("c", "d"), ("e", "f")]
    payload = {
        "pairs": [
            {"n": 1, "won": "B", "sure": 9, "why": "une  histoire"},
            {"n": 1, "won": "A"},
            {"n": 2, "won": "les deux"},
            {"n": 7, "won": "A"},
            {"n": 3, "won": "a"},
        ]
    }
    first, last = duel.parse(payload, pairs)
    assert (first.won, first.lost, first.sure, first.why) == ("b", "a", 5, "une histoire")
    assert (last.won, last.sure) == ("e", 3)
    assert duel.parse("rien", pairs) == []


def longest(sure=4, asked=None):
    """A judge who always prefers the longest text, and writes down how many pairs it was given."""

    async def ask(system, text):
        rows = re.findall(r"### Paire (\d+)\nA : (.*)\n\nB : (.*)", text)
        if asked is not None:
            asked.append(len(rows))
        return {
            "pairs": [
                {"n": int(n), "won": "A" if len(a) > len(b) else "B", "sure": sure, "why": "long"}
                for n, a, b in rows
            ]
        }

    return ask


def silent(asked):
    async def ask(system, text):
        asked.append(text)
        return {"pairs": []}

    return ask


WORDS = {f"c{n}": "mot " * (n + 1) for n in range(12)}


def test_the_best_clip_comes_out_whatever_the_reading_order():
    board = asyncio.run(duel.play(WORDS, longest(), rounds=6))
    ranked = [name for name, _ in board.ranked()]
    assert ranked[0] == "c11" and ranked[-1] == "c0"


def test_when_only_the_top_matters_the_weaker_half_stops_playing():
    everybody, halved = [], []
    asyncio.run(duel.play(WORDS, longest(asked=everybody), rounds=5))
    board = asyncio.run(duel.play(WORDS, longest(asked=halved), rounds=5, halve=True))
    assert sum(halved) < sum(everybody)
    assert board.ranked()[0][0] == "c11"
    late = {n for d in board.duels[sum(halved[:-1]) :] for n in (d.a, d.b)}
    assert late <= {f"c{n}" for n in range(6, 12)}


def test_new_clips_join_a_board_and_lost_ones_leave_it():
    board, asked = fought(("a", "b", 4), ("b", "c", 4)), []
    words = {"a": "un", "b": "deux", "z": "trois"}
    board = asyncio.run(duel.play(words, silent(asked), board=board, rounds=1))
    assert board.names == ["a", "b", "z"] and len(board.duels) == 1
    assert len(asked) == 1


def test_the_judge_is_shown_real_pairs_every_other_round():
    asked = []
    asyncio.run(
        duel.play({n: n for n in "abcd"}, silent(asked), rounds=2, seen="Paire connue : A")
    )
    assert ["Paire connue" in text for text in asked] == [False, True]


def test_the_versions_of_one_story_all_meet_once():
    words = {n: "mot " * (k + 1) for k, n in enumerate("abcd")}
    board = asyncio.run(duel.compare(words, longest()))
    assert len({frozenset((d.a, d.b)) for d in board.duels}) == len(board.duels) == 6
    assert [name for name, _ in board.ranked()] == ["d", "c", "b", "a"]
    assert {d.a for d in board.duels} > {"a"}  # the order of reading is not always the same


def test_a_cut_is_refused_only_when_the_judge_is_sure_twice():
    long, short = "un deux trois quatre", "un deux"
    assert asyncio.run(duel.lost_by(short, long, longest())) == "long"
    assert asyncio.run(duel.lost_by(long, short, longest())) == ""
    assert asyncio.run(duel.lost_by(short, long, longest(sure=2))) == ""

    async def first_read_wins(system, text):  # it only likes what it reads first: worth nothing
        return {"pairs": [{"n": 1, "won": "A", "sure": 5, "why": "le premier"}]}

    assert asyncio.run(duel.lost_by(short, long, first_read_wins)) == ""


def test_a_judge_who_is_sure_twice_and_gives_no_reason_still_refuses_the_cut():
    async def sure_and_mute(system, text):
        first, second = re.findall(r"^[AB] : (.*)$", text, re.M)
        return {"pairs": [{"n": 1, "won": "A" if len(first) > len(second) else "B", "sure": 5}]}

    assert asyncio.run(duel.lost_by("un deux", "un deux trois quatre", sure_and_mute))

