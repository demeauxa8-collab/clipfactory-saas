"""Montage joints: white dip on a scene change, hard cut inside one scene."""

import pytest
import structlog

from app.models import (
    MontageCandidate,
    MontageSegment,
    SegmentVision,
    Transcript,
    TranscriptWord,
    VisionResult,
)
from app.pipeline.clip_render import ClipRejected, prepare_candidate_edit
from app.pipeline.runner import _transitions_for_candidate

log = structlog.get_logger()


def _vision(decor="studio podcast", person=True):
    return VisionResult(decor=decor, person_visible=person, energy=60, action="talking head",
                        proof_objects=[], problems=[], visual_score=70, face_center_x=0.5)


def _candidate(visions):
    segments = [
        MontageSegment("setup", 0.0, 8.0),
        MontageSegment("payoff", 20.0, 28.0),
        MontageSegment("payoff", 40.0, 48.0),
    ][: len(visions)]
    return MontageCandidate(
        title="t", hook=None, segments=segments, rationale="r", score_total=60,
        score_breakdown={},
        vision_per_segment=[
            SegmentVision(segment_idx=i, frames_used=3, vision=v) for i, v in enumerate(visions)
        ],
    )


def test_same_scene_is_a_cut_and_a_scene_change_is_a_white_dip():
    same, other = _vision(), _vision(decor="outdoor")
    assert _transitions_for_candidate(
        _candidate([same, same, other]), candidate_idx=0, log_ctx=log
    ) == ["cut", "white_dip"]


def test_missing_vision_counts_as_a_scene_change():
    assert _transitions_for_candidate(
        _candidate([_vision(), None]), candidate_idx=0, log_ctx=log
    ) == ["white_dip"]


def test_single_segment_has_no_joint():
    assert _transitions_for_candidate(_candidate([_vision()]), candidate_idx=0, log_ctx=log) == []


def _transcript():
    words = [TranscriptWord(f"w{i}", i * 0.5, i * 0.5 + 0.4) for i in range(120)]
    return Transcript(" ".join(w.word for w in words), words)


def test_prepared_edit_carries_the_joint_choice_into_the_edl():
    candidate = MontageCandidate(
        title="t", hook=None,
        segments=[MontageSegment("setup", 1.0, 9.9), MontageSegment("payoff", 30.0, 39.9)],
        rationale="r", score_total=60, score_breakdown={},
    )
    prepared = prepare_candidate_edit(
        candidate, _transcript(), source_duration_seconds=60.0,
        framings=[("fit_blur", 0.5), ("fit_blur", 0.5)], transitions=["white_dip"],
    )
    assert [shot.transition_out for shot in prepared.edl.shots] == ["white_dip", "hard_cut"]


@pytest.mark.parametrize("transitions", [["dissolve"], ["cut", "cut"]])
def test_prepared_edit_rejects_an_unknown_or_miscounted_joint(transitions):
    candidate = MontageCandidate(
        title="t", hook=None,
        segments=[MontageSegment("setup", 1.0, 9.9), MontageSegment("payoff", 30.0, 39.9)],
        rationale="r", score_total=60, score_breakdown={},
    )
    with pytest.raises(ClipRejected, match="invalid_transitions"):
        prepare_candidate_edit(
            candidate, _transcript(), source_duration_seconds=60.0,
            framings=[("fit_blur", 0.5), ("fit_blur", 0.5)], transitions=transitions,
        )
