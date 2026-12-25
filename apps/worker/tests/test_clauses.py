"""Clauses of an episode, and the silences the ASR clock hides. No model call."""

import pytest
from montage_story import EPISODE, talk

from app.models import Transcript, TranscriptWord
from app.pipeline.clauses import build_clauses, clause_label, parse_label, pause_after


def steady(count, *, late_from=None, late=0.0):
    """Words of 0.4 s every 0.5 s; from ``late_from`` on they come later."""
    return Transcript("x", [
        TranscriptWord(f"m{i}", i * 0.5 + (late if late_from is not None and i >= late_from
                                           else 0.0),
                       i * 0.5 + 0.4 + (late if late_from is not None and i >= late_from
                                        else 0.0))
        for i in range(count)
    ], language="fr")


def spans(units):
    return [(u.from_word, u.to_word) for u in units]


def test_sentence_ends_close_clauses_and_every_word_is_kept_once():
    units = build_clauses(talk(EPISODE))
    assert [u.label for u in units] == [f"U{i:04d}" for i in range(1, 13)]
    assert all(u.terminal for u in units)
    assert spans(units) == [(6 * i, 6 * i + 5) for i in range(12)]
    assert units[3].text == "On a perdu dix mille euros."


def test_a_pause_or_a_long_clause_splits_where_the_speaker_breathes():
    paused = build_clauses(steady(24, late_from=9, late=0.5), marks={})
    assert spans(paused)[0] == (0, 8)
    assert not paused[0].terminal and paused[0].pause_after == pytest.approx(0.6)
    # A comma only counts once the clause is long; no clause runs past 8.5 s.
    assert spans(build_clauses(steady(24), marks={3: ",", 11: ","})) == [(0, 11), (12, 23)]
    assert spans(build_clauses(steady(24), marks={})) == [(0, 17), (18, 23)]


def test_the_last_words_of_an_episode_always_make_a_clause():
    units = build_clauses(steady(3), marks={})
    assert spans(units) == [(0, 2)] and not units[0].terminal


def test_a_silence_glued_to_the_next_word_is_found():
    """The ASR gives "dans" 1.7 s and no gap: 1.3 s of it is silence."""
    words = [TranscriptWord("fermé", 0.0, 0.4), TranscriptWord("dans", 0.4, 2.1),
             TranscriptWord("la", 2.1, 2.3), TranscriptWord("150", 2.3, 3.2)]
    transcript = Transcript("x", words, language="fr")
    assert pause_after(0, transcript) == pytest.approx(1.7 - (0.15 + 4 * 0.065))
    assert pause_after(1, transcript) == 0.0
    # "150" is said "cent cinquante": 0.9 s of it is speech, not silence.
    assert pause_after(2, transcript) == 0.0
    assert pause_after(3, transcript) > 5  # nothing after the last word


def test_a_hidden_silence_also_closes_a_clause():
    words = [*steady(8).words]
    last = words[-1].end
    words += [TranscriptWord("puis", last, last + 1.6), TranscriptWord("rien", last + 1.6,
                                                                       last + 2.0)]
    assert spans(build_clauses(Transcript("x", words, language="fr"), marks={})) == [
        (0, 7), (8, 9)]


@pytest.mark.parametrize("label,index", [("U0012", 11), ("u12", 11), (12, 11), ("U0000", None),
                                         ("U0013", None), ("P3", None), (None, None)])
def test_labels_are_parsed_strictly(label, index):
    assert parse_label(label, 12) == index
    if index is not None:
        assert clause_label(index) == "U0012"
