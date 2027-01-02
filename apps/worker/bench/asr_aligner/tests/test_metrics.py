from __future__ import annotations

import math

import numpy as np
import pytest
from metrics import (
    Word,
    detect_energy_onset,
    lexical_metrics,
    majority_reference,
    matched_word_indices,
    normalize_tokens,
    onset_summary,
    parse_words,
    sample_words,
    timing_metrics,
    wer_counts,
    word_dicts,
)


@pytest.mark.parametrize("start,end", [(-1, 0), (1, 0), (math.nan, 1), (0, math.inf)])
def test_word_invalid_interval(start, end):
    with pytest.raises(ValueError):
        Word("word", start, end)


def test_word_zero_is_kept_and_empty_rejected():
    assert Word("x", 0, 0).end == 0
    with pytest.raises(ValueError, match="empty"):
        Word(" ", 0, 1)


@pytest.mark.parametrize("nested", [False, True])
def test_parse_words_both_shapes(nested):
    value = [{"word": " hello", "start": 0, "end": 0.1}]
    payload = {"segments": [{"words": value}]} if nested else {"words": value}
    assert parse_words(payload) == [Word("hello", 0, 0.1)]


@pytest.mark.parametrize(
    "payload", [{}, {"words": []}, {"words": [{"word": "x", "start": "bad", "end": 2}]}]
)
def test_parse_missing_or_malformed_never_silently_removed(payload):
    with pytest.raises(ValueError):
        parse_words(payload)


def test_timing_denominators_and_no_repair():
    words = [Word("a", 0, 0.2), Word("b", 0.2, 0.2), Word("c", 0.19, 0.3), Word("d", 0.5, 1.2)]
    result = timing_metrics(words, 1)
    assert result["zero_gap_fraction"] == 1 / 3
    assert result["zero_duration_fraction"] == 1 / 4
    assert result["overlapping_gaps"] == 1
    assert result["out_of_order_starts"] == 1
    assert result["out_of_audio_words"] == 1
    assert words[1].start == words[1].end


def test_empty_and_single_timing():
    assert timing_metrics([], 1)["zero_duration_fraction"] is None
    assert timing_metrics([Word("a", 0, 1)], 1)["zero_gap_fraction"] is None
    with pytest.raises(ValueError):
        timing_metrics([], 0)


def test_unicode_and_elision_normalization():
    assert normalize_tokens("C\u2019est L'ÉTE\u0301, 42 !") == ["c", "est", "l", "été", "42"]
    assert normalize_tokens("c 'est") == normalize_tokens("c'est")
    assert normalize_tokens("") == []


def test_lexical_punctuation_and_elisions():
    words = [Word("c", 0, 0.1), Word("'est", 0.1, 0.3), Word("bien.", 0.3, 0.5)]
    result = lexical_metrics("C'est bien. J\u2019aime ça !", words, "fr")
    assert result["sentence_marks_in_text"] == 2
    assert result["punctuated_word_tokens"] == 1
    assert result["joined_french_elisions"] == 2
    assert result["possible_split_french_elisions"] == 1
    assert lexical_metrics("", [], "fr")["joined_french_elisions"] == 0
    assert lexical_metrics("a", words, "en")["possible_split_french_elisions"] is None


def test_french_split_elisions_accept_curly_prefix_apostrophes():
    words = [Word("c\u2019", 0, 0.1), Word("est", 0.1, 0.2)]
    assert lexical_metrics("c\u2019 est", words, "fr")["possible_split_french_elisions"] == 1


@pytest.mark.parametrize(
    "ref,hyp,s,d,i",
    [
        ("a b c", "a x c", 1, 0, 0),
        ("a b", "a", 0, 1, 0),
        ("a", "a b", 0, 0, 1),
        ("a b", "", 0, 2, 0),
        ("", "a b", 0, 0, 2),
        ("bonjour !", "Bonjour.", 0, 0, 0),
    ],
)
def test_wer_exact_counts(ref, hyp, s, d, i):
    result = wer_counts(ref, hyp)
    assert (result["substitutions"], result["deletions"], result["insertions"]) == (s, d, i)
    assert result["edits"] == s + d + i
    assert result["wer"] == ((s + d + i) / len(normalize_tokens(ref)) if ref else None)


def test_majority_substitution_insertion_deletion_and_abstention():
    result = majority_reference(
        {"a": "hello nice world", "b": "hello nice world", "c": "hello old world"}
    )
    assert result["text"] == "hello nice world"
    assert result["status"] == "unreviewed_majority_draft"
    assert result["disagreements"][0]["strict_majority"]
    assert majority_reference({"a": "a x b", "b": "a x b", "c": "a b"})["text"] == "a x b"
    assert majority_reference({"a": "a b", "b": "a b", "c": "a x b"})["text"] == "a b"
    tie = majority_reference({"a": "a", "b": "b", "c": "c", "d": "d"})
    assert not tie["disagreements"][0]["strict_majority"]
    with pytest.raises(ValueError, match="three"):
        majority_reference({"a": "x", "b": "x"})


def test_mapping_never_interpolates_missing_or_split_word():
    reference = [Word("c'est", 0, 1), Word("bon", 1, 2), Word("oui", 2, 3)]
    hypothesis = [Word("c", 0, 0.2), Word("est", 0.2, 1), Word("bon", 1.1, 2)]
    assert matched_word_indices(reference, hypothesis) == {1: 2}
    assert matched_word_indices([], []) == {}


def test_sampling_is_fixed_without_replacement():
    words = [Word(str(i), i, i + 0.1) for i in range(10)]
    assert sample_words(words, 5, 1) == sample_words(words, 5, 1)
    assert len(sample_words(words, 20, 1)) == 10
    assert sample_words([], 10, 1) == []
    with pytest.raises(ValueError):
        sample_words(words, -1, 1)


def test_energy_onset_uses_waveform_not_anchor():
    sr = 16000
    audio = np.zeros(sr)
    audio[8000:] = 0.5
    result = detect_energy_onset(audio, sr, 0.6)
    assert result["onset"] == pytest.approx(0.5, abs=0.005)
    assert result["onset"] != 0.6


@pytest.mark.parametrize("audio", [np.zeros(16000), np.ones(16000) * 0.5])
def test_energy_unidentifiable_is_missing(audio):
    assert detect_energy_onset(audio, 16000, 0.5)["onset"] is None


def test_energy_invalid_and_short_input():
    with pytest.raises(ValueError):
        detect_energy_onset(np.zeros((2, 3)), 16000, 0.1)
    assert detect_energy_onset(np.zeros(10), 16000, 0)["reason"] == "short_window"


def test_onset_summary_signed_bias_and_missing():
    assert onset_summary([])["mae_ms"] is None
    result = onset_summary([-0.1, 0.2])
    assert result["mae_ms"] == pytest.approx(150)
    assert result["median_signed_ms"] == pytest.approx(50)


def test_serialization_round_trip():
    words = [Word("test", 0, 1)]
    assert [Word(**w) for w in word_dicts(words)] == words


@pytest.mark.parametrize("duration,epsilon", [(float("nan"), 0), (1, float("inf"))])
def test_non_finite_timing_settings_fail(duration, epsilon):
    with pytest.raises(ValueError):
        timing_metrics([], duration, epsilon)


@pytest.mark.parametrize("anchor", [-1, float("nan"), float("inf")])
def test_energy_rejects_invalid_anchor(anchor):
    with pytest.raises(ValueError):
        detect_energy_onset(np.zeros(16000), 16000, anchor)


def test_energy_rejects_non_finite_samples_and_errors():
    with pytest.raises(ValueError):
        detect_energy_onset(np.array([float("nan")]), 16000, 0)
    with pytest.raises(ValueError):
        onset_summary([float("inf")])


def test_edge_energy_flags_silence_without_claiming_hallucination():
    from metrics import edge_diagnostics

    samples = np.zeros(48000)
    samples[:8000] = 0.1
    words = [Word("audible", 0, 0.5), Word("quiet", 2.5, 3), Word("point", 2.6, 2.6)]
    result = edge_diagnostics(words, samples, 16000, edge_seconds=1, silence_db=-50)
    assert result["opening"] == {"word_intervals": 1, "audible_energy": 1}
    assert result["ending"] == {
        "word_intervals": 2,
        "low_energy": 1,
        "unmeasurable_word_interval": 1,
    }
    assert words[1] == Word("quiet", 2.5, 3)
    assert edge_diagnostics([], samples, 16000, 1, -50)["opening"] == {"word_intervals": 0}


@pytest.mark.parametrize(
    "audio,sr,edge,db",
    [(np.zeros((2, 2)), 16000, 1, -50), ([], 0, 1, -50), ([], 16000, 0, -50), ([], 16000, 1, 0)],
)
def test_edge_energy_invalid_parameters(audio, sr, edge, db):
    from metrics import edge_diagnostics

    with pytest.raises(ValueError):
        edge_diagnostics([], audio, sr, edge, db)
