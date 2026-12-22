"""The voice of a clip: which words are heard, when, and what may be moved. No model call."""

import pytest
from v4_story import material

from app.pipeline.v4 import cut as cutting
from app.pipeline.v4 import ideas, review, straight
from app.pipeline.v4.scout import Moment
from app.pipeline.v4.voice import KEPT_PAUSE, Piece, heard, lay, pieces_from

M = material(gaps={2: 1.5})  # a long silence after "catastrophe" (word 17)
ALL = ((0, 71),)
PLACE = Moment(0, 0, 11, 0, 11, "Une boutique qui coule", "", "", "histoire", 8)


def test_pieces_come_from_the_words_that_were_given():
    raw = [
        {"from": 2, "to": 5},
        {"from": 60, "to": 99},
        {"from": "6", "to": 11},
        {"from": 9, "to": 7},
    ]
    assert pieces_from(raw, ((0, 20),)) == [Piece(2, 5)]


def test_two_pieces_that_follow_each_other_are_one():
    raw = [{"from": 0, "to": 5}, {"from": 6, "to": 11, "wait": 0.5}]
    assert pieces_from(raw, ALL) == [Piece(0, 11, wait=0.5)]


def test_a_long_pause_is_cut_unless_the_piece_breathes():
    cut, alive = lay(M, [Piece(12, 23)]), lay(M, [Piece(12, 23, breathe=True)])
    assert alive.duration - cut.duration == pytest.approx(1.2 - KEPT_PAUSE, abs=0.15)
    assert [w.word for w in cut.spoken] == list(range(12, 24))


def test_every_word_is_heard_in_order_and_nothing_overlaps():
    voice = lay(M, [Piece(24, 35, wait=0.8), Piece(0, 17)])
    assert all(a.at <= b.at for a, b in zip(voice.spoken, voice.spoken[1:], strict=False))
    assert all(a.until <= b.at + 1e-6 for a, b in zip(voice.runs, voice.runs[1:], strict=False))
    assert voice.runs[-1].until == pytest.approx(voice.duration, abs=0.01)
    assert "(0,8 s de silence) |" in heard(voice)


def test_a_position_can_be_a_word_a_silence_or_a_shift():
    voice = lay(M, [Piece(0, 5, wait=0.8), Piece(24, 35)])
    assert voice.position("7") == pytest.approx(voice.spoken[6].at)
    assert voice.position("S1") == pytest.approx(voice.silences[0].at)
    assert voice.position("7+0.3") == pytest.approx(voice.spoken[6].at + 0.3)
    assert voice.position("80") is None
    assert voice.position("bientôt") is None


def test_going_back_and_jumping_far_ahead_are_moves_but_trimming_is_not():
    assert ideas.moves([Piece(0, 5), Piece(12, 17), Piece(24, 35)]) == 0
    assert ideas.moves([Piece(24, 35), Piece(0, 5)]) == 1
    assert ideas.moves([Piece(0, 5), Piece(5 + ideas.FAR_WORDS + 1, 71)]) == 1


def test_only_the_longest_silences_stay():
    waits = [p.wait for p in ideas.calm([Piece(0, 1, 1.5), Piece(2, 3, 0.8), Piece(4, 5, 0.6)])]
    assert waits == [1.5, 0.8, 0.0]
    assert sum(waits) <= ideas.MAX_SILENCE


def cuts(*keeps, place="E1"):
    return {
        "cuts": [{"place": place, "title": "La boutique", "strip": "x", "keep": k} for k in keeps]
    }


def test_a_plain_cut_keeps_the_order_of_the_episode():
    forward = [{"from": 0, "to": 17}, {"from": 24, "to": 41}]
    backward = [{"from": 24, "to": 41}, {"from": 0, "to": 17}]
    found = straight.parse(cuts(forward, backward, forward), M, [(PLACE, ALL)])
    assert [[(p.first, p.last) for p in idea.pieces] for idea in found] == [[(0, 17), (24, 41)]]
    assert found[0].form == straight.FORM


def test_a_plain_cut_cannot_be_chopped_nor_come_from_nowhere():
    crumbs = [{"from": n, "to": n + 5} for n in range(0, 60, 12)]
    assert len(crumbs) == straight.MAX_TRIMS + 2
    assert straight.parse(cuts(crumbs), M, [(PLACE, ALL)]) == []
    assert straight.parse(cuts([{"from": 0, "to": 41}], place="E7"), M, [(PLACE, ALL)]) == []


def idea(first, last, form="droit"):
    pieces = [Piece(first, last)]
    return ideas.Idea(0, form, "", "", pieces, lay(M, pieces), ALL)


def test_a_batch_never_holds_the_same_clip_twice():
    clips = {"a": idea(0, 29), "b": idea(3, 29), "c": idea(36, 65), "d": idea(30, 60)}
    kept = ideas.batch(clips, {"a": 2.0, "b": 1.9, "c": 1.0, "d": 0.5}, count=5)
    assert kept == ["a", "c"]


def test_two_clips_of_one_form_stay_only_when_there_is_nothing_else():
    clips = {"a": idea(0, 23, "scene"), "b": idea(24, 47, "scene"), "c": idea(48, 71, "aveu")}
    strength = {"a": 2.0, "b": 1.0, "c": 0.0}
    assert ideas.batch(clips, strength, count=2) == ["a", "c"]
    assert ideas.batch(clips, strength, count=3) == ["a", "c", "b"]


def answer(pieces, reads="", **more):
    voice = [{"from": a, "to": b} for a, b in pieces]
    return {"voice": voice, "reads": reads, "strip": "une boutique vide\net un client", **more}


def test_the_voice_cutter_trims_and_never_rearranges():
    told = idea(0, 47)
    trimmed, why = cutting.parse(answer([(0, 11), (18, 47)]), M, told)
    assert not why and [p.first for p in trimmed.pieces] == [0, 18]
    shuffled = [(36, 47), (18, 23), (0, 11)]
    moved, why = cutting.parse(answer(shuffled), M, told)
    assert moved is None and "déplacé" in why


def test_numbers_that_do_not_say_what_was_written_are_refused():
    cut, why = cutting.parse(
        answer([(0, 47)], reads="tout autre chose, sans rapport"), M, idea(0, 47)
    )
    assert cut is None and "Corrige les numéros" in why


def test_spelling_corrects_a_word_and_never_replaces_it():
    asked = {"4": "Boutique", "5": "chameau", "60": "Aujourd'hui", "x": "y"}
    cut, _ = cutting.parse(answer([(0, 47)], spelling=asked), M, idea(0, 47))
    assert cut.spelling == {4: "Boutique", 60: "Aujourd'hui"}  # word 5 is "seuls"


def test_a_reader_who_does_not_answer_has_not_approved():
    fine = {"true": True, "strip_true": True, "clear": True, "joins": True, "problem": ""}
    assert cutting.refusal(fine) == ""
    assert (
        cutting.refusal({**fine, "joins": False, "problem": "« il » : qui ?"}) == "« il » : qui ?"
    )
    assert cutting.refusal({**fine, "clear": "oui"})
    assert cutting.refusal(None)


def test_a_clip_that_loses_its_viewer_leaves_its_scene_to_the_next_best_script():
    clips = {"a": idea(0, 29), "b": idea(3, 29), "c": idea(0, 17), "d": idea(36, 65)}
    strength = {"a": 2.0, "b": 0.5, "c": 1.0, "d": 1.9}
    assert review.relief("a", clips, strength) == "c"
    assert review.relief("d", clips, strength) is None
    assert review.relief("a", clips, strength, taken=["a", "c"]) is None


def test_the_viewer_says_which_track_must_change():
    left = {"leaves_at_s": 9.0, "because": "ça se répète", "fix": "couper", "price": "couper"}
    watched = review.read(left, 30.0)
    assert (watched.part, round(watched.share, 1)) == ("voice", 0.3)
    assert "9.0 s sur 30.0 s" in watched.told()
    assert review.read({**left, "price": "image"}, 30.0).part == "dress"
    stayed = review.read({"leaves_at_s": None}, 30.0)
    assert (stayed.share, stayed.part, stayed.told()) == (1.0, "", "")
    assert review.read("rien", 30.0) is None
