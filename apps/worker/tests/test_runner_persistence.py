"""What the runner writes into the clips row (no database needed)."""

import json

import pytest

from app.models import ArcSegmentSpec, MontageCandidate, MontageSegment, StoryArc
from app.pipeline.runner import _edited_span_seconds, _segments_to_jsonb


def _candidate(segments, *, link_reason="Same founder, the result of the bet",
               campaign_fit_reason="Shows the margin math the audience asked for"):
    arc = StoryArc(
        title="Bet", arc_type="setup_payoff",
        segments=[ArcSegmentSpec("setup", s.start, s.end, "") for s in segments],
        viral_reason="r", estimated_retention=80, continuity_risk="low",
        link_reason=link_reason, campaign_fit_reason=campaign_fit_reason,
    )
    return MontageCandidate(
        title="Bet", hook="h", segments=segments, rationale="r", score_total=70,
        score_breakdown={"hook": 70}, arc=arc,
    )


def test_montage_duration_is_the_sum_of_its_segments():
    candidate = _candidate([
        MontageSegment("setup", 12.0, 35.0), MontageSegment("payoff", 1233.0, 1245.5),
    ])
    start, end = _edited_span_seconds(candidate)
    assert start == 12.0
    assert end - start == pytest.approx(23.0 + 12.5)  # not 1233.5


def test_single_segment_keeps_its_own_source_window():
    assert _edited_span_seconds(_candidate([MontageSegment("single", 40.25, 71.5)])) == (
        40.25, 71.5,
    )


def test_arc_reasons_are_written_on_every_segment():
    rows = json.loads(_segments_to_jsonb(_candidate([
        MontageSegment("setup", 12.0, 35.0, "on a misé", why="la mise"),
        MontageSegment("payoff", 1233.0, 1245.5, "et on a gagné"),
    ])))
    assert [row["role"] for row in rows] == ["setup", "payoff"]
    for row in rows:
        assert row["link_reason"] == "Same founder, the result of the bet"
        assert row["campaign_fit_reason"] == "Shows the margin math the audience asked for"
    assert rows[0]["why"] == "la mise" and rows[0]["transcript_excerpt"] == "on a misé"


def test_clip_level_evidence_is_merged_and_missing_arc_is_explicit():
    candidate = _candidate([MontageSegment("single", 1.0, 20.0)])
    candidate.arc = None
    rows = json.loads(_segments_to_jsonb(candidate, clip_fields={"judge": {"publishable": True}}))
    assert rows[0]["link_reason"] is None and rows[0]["campaign_fit_reason"] is None
    assert rows[0]["judge"] == {"publishable": True}
