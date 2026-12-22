"""The blind tournament: who meets whom, and what a judge's answer is worth. No model call."""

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


def test_the_best_clip_comes_out_whatever_the_reading_order():
    words = {f"c{n}": "mot " * (n + 1) for n in range(12)}

    def ask(system, text):
        rows = re.findall(r"### Paire (\d+)\nA : (.*)\n\nB : (.*)", text)
        return {
            "pairs": [
                {"n": int(n), "won": "A" if len(a) > len(b) else "B", "sure": 4} for n, a, b in rows
            ]
        }

    ranked = [name for name, _ in duel.play(words, ask, rounds=6, workers=1).ranked()]
    assert ranked[0] == "c11" and ranked[-1] == "c0"


def test_new_clips_join_a_board_and_lost_ones_leave_it():
    board = fought(("a", "b", 4), ("b", "c", 4))
    asked = []

    def ask(system, text):
        asked.append(text)
        return {"pairs": []}

    board = duel.play({"a": "un", "b": "deux", "z": "trois"}, ask, board=board, rounds=1)
    assert board.names == ["a", "b", "z"] and len(board.duels) == 1
    assert len(asked) == 1


def test_the_judge_is_shown_real_pairs_every_other_round():
    asked = []

    def ask(system, text):
        asked.append("Paire connue" in text)
        return {"pairs": []}

    duel.play({n: n for n in "abcd"}, ask, rounds=2, seen="Paire connue : A", workers=1)
    assert asked == [False, True]
