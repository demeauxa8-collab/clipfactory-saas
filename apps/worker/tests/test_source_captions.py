"""Sources that already carry burned-in captions get no second caption layer."""

import asyncio
import json
import shutil
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
import structlog

from app.models import (
    JobContext,
    MontageCandidate,
    MontageSegment,
    SegmentVision,
    Transcript,
    TranscriptWord,
    VisionResult,
)
from app.pipeline import clip_render
from app.pipeline.clip_render import prepare_candidate_edit, render_prepared_candidate
from app.pipeline.ffmpeg import RenderQualityReport
from app.pipeline.runner import _framing_for_candidate, _source_captioned_segments

log = structlog.get_logger()


def _vision(*, burned: bool):
    return VisionResult(decor="studio podcast", person_visible=True, energy=60,
                        action="talking head", proof_objects=[], problems=[],
                        visual_score=75, face_center_x=0.42, burned_captions=burned)


def _transcript():
    words = [TranscriptWord(f"mot{i}", i * 0.5, i * 0.5 + 0.44) for i in range(80)]
    return Transcript(" ".join(w.word for w in words), words)


def _candidate(burned):
    segments = [MontageSegment("setup", 1.0, 14.44), MontageSegment("payoff", 20.0, 33.44)]
    return MontageCandidate(
        title="t", hook=None, segments=segments[: len(burned)], rationale="r",
        score_total=60, score_breakdown={},
        vision_per_segment=[
            SegmentVision(segment_idx=i, frames_used=4, vision=_vision(burned=b))
            for i, b in enumerate(burned)
        ],
    )


def _ctx():
    return JobContext(job_id="j", user_id="u", campaign={}, source_url="x",
                      target_clip_count=1, workdir="/tmp")


def test_captioned_source_is_framed_whole_even_with_a_face():
    candidate = _candidate([True, False])
    assert _source_captioned_segments(candidate) == [True, False]
    framings = _framing_for_candidate(_ctx(), candidate, candidate_idx=0, log_ctx=log)
    assert framings == [("fit_blur", 0.5), ("face_crop", 0.42)]


def test_missing_vision_keeps_our_captions():
    candidate = _candidate([False])
    candidate.vision_per_segment = []
    assert _source_captioned_segments(candidate) == [False]


def test_only_uncaptioned_shots_get_our_cues_and_qc_still_passes():
    prepared = prepare_candidate_edit(
        _candidate([True, False]), _transcript(), source_duration_seconds=40.0,
        framings=[("fit_blur", 0.5), ("face_crop", 0.42)], source_captioned=[True, False],
    )
    assert [shot.caption_theme for shot in prepared.edl.shots] == ["none", "standard_karaoke"]
    assert prepared.qc.status == "pass"
    assert {cue.shot_id for cue in prepared.captions.cues} == {"segment_01"}
    # Our shot is still captioned word for word.
    payoff = prepared.edl.shots[1]
    assert {w.word_id for cue in prepared.captions.cues for w in cue.words} == set(
        range(payoff.from_word_id, payoff.to_word_id + 1)
    )


async def test_a_fully_source_captioned_clip_renders_without_a_caption_file(monkeypatch, tmp_path):
    prepared = prepare_candidate_edit(
        _candidate([True]), _transcript(), source_duration_seconds=40.0,
        framings=[("fit_blur", 0.5)], source_captioned=[True],
    )
    assert not prepared.captions.cues
    output = tmp_path / "clip.mp4"
    calls = []

    async def render(**kwargs):
        calls.append(kwargs)
        output.write_bytes(b"verified fixture output")

    quality = RenderQualityReport(True, [], 13.44, 13.44, True, -18, 120)
    monkeypatch.setattr(clip_render, "render_compiled_edl", render)
    monkeypatch.setattr(clip_render, "validate_rendered_clip", AsyncMock(return_value=quality))
    result = await render_prepared_candidate(
        prepared=prepared, source="source.mp4", transcript=_transcript(),
        out_path=str(output), source_sha256="a" * 64,
    )
    assert calls[0]["subtitles_path"] is None
    manifest = json.loads(Path(result.manifest_path).read_text())
    assert manifest["captions_sha256"] is None
    assert manifest["source_captioned_shots"] == ["segment_00"]
    assert not output.with_suffix(".ass").exists()


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg required")
async def test_real_render_of_a_source_captioned_clip(tmp_path):
    source = tmp_path / "source.mp4"
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", "testsrc=size=640x360:rate=30:duration=40",
        "-f", "lavfi", "-i", "sine=frequency=330:sample_rate=48000:duration=40",
        "-shortest", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
        "-c:a", "aac", str(source),
    )
    assert await proc.wait() == 0
    prepared = prepare_candidate_edit(
        _candidate([True]), _transcript(), source_duration_seconds=40.0,
        framings=[("fit_blur", 0.5)], source_captioned=[True],
    )
    delivered = await render_prepared_candidate(
        prepared=prepared, source=str(source), transcript=_transcript(),
        out_path=str(tmp_path / "clip.mp4"), source_sha256="b" * 64,
    )
    assert delivered.quality.ok, delivered.quality.problems
    assert delivered.rendered_duration_seconds == pytest.approx(13.44 + 0.0, abs=0.05)
