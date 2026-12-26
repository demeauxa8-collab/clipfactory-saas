"""Editorial boundary repair: sentence-end endings, self-contained openings,
18-60 s, in phrase units only."""

import pytest

from app.models import Transcript, TranscriptWord
from app.pipeline.boundary_repair import (
    EditorialRejection,
    repair_candidate,
    shorten_last_segment,
    total_seconds,
    word_bounds,
)
from app.pipeline.phrases import EditorialPhrase

# --- repair ----------------------------------------------------------------------


def _manual(specs):
    """Phrases built by hand: (seconds, terminal, first_word, last_word, gap_before)."""
    words, phrases, t = [], [], 0.0
    for index, (seconds, terminal, first, last, gap) in enumerate(specs):
        t += gap
        count = max(2, round(seconds))
        step = seconds / count
        ids = []
        for k in range(count):
            token = first if k == 0 else (last if k == count - 1 else f"mot{index}x{k}")
            words.append(TranscriptWord(token, t, t + step * 0.9))
            ids.append(len(words) - 1)
            t += step
        phrases.append(EditorialPhrase(
            index, ids[0], ids[-1], words[ids[0]].start, words[ids[-1]].end, terminal,
            "text", True,
        ))
    return Transcript("x", words), phrases


def _plain(n=12, seconds=6.0):
    return _manual([(seconds, True, "Voici", "fin", 0.2)] * n)


def _seg(*spans):
    return [{"from_phrase": a, "to_phrase": b} for a, b in spans]


def test_a_clean_candidate_is_kept_as_proposed():
    t, phrases = _plain()
    repaired = repair_candidate(_seg((2, 6)), phrases, t)
    assert repaired.spans == [(2, 6)] and repaired.notes == []
    assert 22 <= total_seconds(repaired.spans, phrases) <= 58


def test_dependent_opening_pulls_in_the_previous_sentence():
    specs = [(6.0, True, "Voici", "fin", 0.2)] * 8
    specs[3] = (6.0, True, "Mais", "fin", 0.2)
    t, phrases = _manual(specs)
    repaired = repair_candidate(_seg((3, 6)), phrases, t)
    assert repaired.spans == [(2, 6)]
    assert repaired.notes[0].action == "extended_start"


def test_dependent_opening_moves_forward_when_it_cannot_go_back():
    specs = [(6.0, True, "Voici", "fin", 0.2)] * 8
    specs[0] = (6.0, True, "Donc", "fin", 0.2)
    t, phrases = _manual(specs)
    repaired = repair_candidate(_seg((0, 4)), phrases, t)
    assert repaired.spans == [(1, 4)] and repaired.notes[0].action == "advanced_start"


def test_non_terminal_ending_is_extended_to_the_sentence_end():
    specs = [(6.0, True, "Voici", "fin", 0.2)] * 8
    specs[4] = (6.0, False, "Voici", "suite", 0.2)
    t, phrases = _manual(specs)
    repaired = repair_candidate(_seg((1, 4)), phrases, t)
    assert repaired.spans == [(1, 5)] and repaired.notes[0].action == "extended_end"


def test_a_connector_at_the_end_counts_as_unfinished():
    specs = [(6.0, True, "Voici", "fin", 0.2)] * 8
    specs[4] = (6.0, True, "Voici", "et", 0.2)  # "... et." is not an ending
    t, phrases = _manual(specs)
    repaired = repair_candidate(_seg((1, 4)), phrases, t)
    assert repaired.spans == [(1, 5)]


def test_ending_never_crosses_a_turn_sized_pause_and_shortens_instead():
    specs = [(6.0, True, "Voici", "fin", 0.2)] * 8
    specs[4] = (6.0, False, "Voici", "suite", 0.2)
    specs[5] = (6.0, True, "Comment", "frérot", 2.0)  # next speaker, after 2 s
    t, phrases = _manual(specs)
    repaired = repair_candidate(_seg((0, 4)), phrases, t)
    assert repaired.spans == [(0, 3)] and repaired.notes[0].action == "shortened_end"


def test_unfixable_ending_is_rejected():
    t, phrases = _manual([(6.0, False, "Voici", "suite", 0.2)] * 6)
    with pytest.raises(EditorialRejection, match="nonterminal_ending"):
        repair_candidate(_seg((0, 4)), phrases, t)


def test_too_long_is_shortened_on_a_terminal_phrase_and_too_short_extended():
    t, phrases = _plain()
    long = repair_candidate(_seg((0, 11)), phrases, t)
    assert long.notes[-1].action == "shortened_to_fit"
    assert total_seconds(long.spans, phrases) <= 58
    short = repair_candidate(_seg((3, 4)), phrases, t)
    assert short.notes[-1].action == "extended_to_fit"
    assert 22 <= total_seconds(short.spans, phrases) <= 58


def test_a_word_without_duration_cannot_be_cut_on():
    t, phrases = _plain()
    phrases[3] = EditorialPhrase(3, phrases[3].from_word, phrases[3].to_word, phrases[3].start,
                                 phrases[3].end, True, "text", False)
    with pytest.raises(EditorialRejection, match="unresolved_asr_clock"):
        repair_candidate(_seg((2, 6)), phrases, t)


@pytest.mark.parametrize(
    ("segments", "reason"),
    [
        ([], "segment_count"),
        (_seg((0, 1), (3, 4), (6, 7)), "segment_count"),
        ([{"from_phrase": "2", "to_phrase": 5}], "invalid_phrase_ids"),
        (_seg((5, 99)), "invalid_phrase_ids"),
        (_seg((4, 6), (5, 9)), "order_overlap"),
        ("P3-P5", "segment_count"),
    ],
)
def test_malformed_answers_are_rejected_with_a_closed_reason(segments, reason):
    t, phrases = _plain()
    with pytest.raises(EditorialRejection) as raised:
        repair_candidate(segments, phrases, t)
    assert raised.value.reason == reason


def test_two_segments_keep_order_and_each_is_checked():
    t, phrases = _plain()
    repaired = repair_candidate(_seg((0, 1), (6, 8)), phrases, t)
    assert repaired.spans == [(0, 1), (6, 8)]
    assert word_bounds(repaired.spans, phrases)[1] == (phrases[6].from_word, phrases[8].to_word)


def test_shortening_before_a_transcript_hole_respects_the_floor():
    t, phrases = _plain()
    assert shorten_last_segment([(2, 6)], phrases, t) == [(2, 5)]
    assert shorten_last_segment([(2, 4)], phrases, t) is None  # would fall under 18 s
