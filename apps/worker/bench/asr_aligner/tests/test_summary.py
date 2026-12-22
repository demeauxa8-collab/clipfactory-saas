from __future__ import annotations

import pytest
from summarize import summarize


def test_summary_weights_denominators_and_preserves_every_uncertain_reservation():
    base = {
        "engine": "test/engine",
        "variant": "native",
        "wer_reviewed": None,
        "sentence_marks_in_text": 1,
        "joined_french_elision_word_tokens": 0,
        "possible_split_french_elisions": 0,
        "onset_sampled": 1,
        "onset_errors": [],
        "latency_seconds": 1,
        "alignment_seconds": None,
        "zero_duration_words": 0,
    }
    rows = [
        {
            **base,
            "source": "a",
            "duration": 300,
            "words": 3,
            "gaps": 2,
            "zero_gaps": 1,
            "api_cost_usd": 0.01,
            "wer_majority_draft": {"reference_words": 3, "hypothesis_words": 3, "edits": 1},
        },
        {
            **base,
            "source": "b",
            "duration": 600,
            "words": 7,
            "gaps": 6,
            "zero_gaps": 0,
            "api_cost_usd": 0.02,
            "wer_majority_draft": {"reference_words": 7, "hypothesis_words": 7, "edits": 2},
        },
    ]
    result = summarize(
        rows,
        {
            "calls": [
                {"state": "settled", "cost_usd": "0.03"},
                {"state": "rejected_held", "reserved_usd": "0.08"},
                {"state": "pending", "reserved_usd": "0.12", "cost_usd": None},
                {"state": "cost_exceeded_reservation", "reserved_usd": "0.1", "cost_usd": "0.2"},
            ]
        },
    )
    assert result["groups"][0]["zero_gap_fraction"] == 1 / 8
    assert result["groups"][0]["pseudo_wer_against_majority_draft"] == 3 / 10
    assert result["groups"][0]["api_cost_usd_per_minute"] == pytest.approx(0.002)
    assert result["accounted_ceiling_usd"] == "0.43"
    assert result["pending_calls"] == 2
    assert result["groups"][0]["onsets"]["measured"] == 0
    for row in rows:
        row["wer_reviewed"] = row["wer_majority_draft"]
    reviewed = summarize(rows, {"calls": []})
    assert reviewed["human_reference_status"] == "complete"
    assert reviewed["groups"][0]["wer_human_reviewed"] == 3 / 10


def test_empty_summary_is_an_error():
    with pytest.raises(ValueError, match="no measurements"):
        summarize([], {"calls": []})
