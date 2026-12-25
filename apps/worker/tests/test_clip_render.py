import json
from dataclasses import replace
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from app.models import MontageCandidate, MontageSegment, Transcript, TranscriptWord
from app.pipeline import clip_render
from app.pipeline.clip_render import ClipRejected, prepare_candidate_edit, render_prepared_candidate
from app.pipeline.edl import CropSpan
from app.pipeline.ffmpeg import FFmpegError, RenderQualityReport
from app.pipeline.treatments import ShotTreatment, ZoomKey


def transcript() -> Transcript:
    words = [TranscriptWord(f"word{i}", i * 0.5, i * 0.5 + 0.44) for i in range(40)]
    return Transcript(" ".join(w.word for w in words), words)


def candidate(start=1.0, end=14.44) -> MontageCandidate:
    return MontageCandidate(
        "Proof",
        "Original hook",
        [MontageSegment("single", start, end)],
        "A complete source passage.",
        80,
        {},
    )


def prepared():
    return prepare_candidate_edit(
        candidate(), transcript(), source_duration_seconds=20, framings=[("fit_blur", 0.5)]
    )


def test_adapter_preserves_all_selected_words_and_persists_compiled_timing():
    selected = candidate()
    result = prepare_candidate_edit(
        selected, transcript(), source_duration_seconds=20, framings=[("fit_blur", 0.5)]
    )
    assert result.qc.status == "pass"
    assert [w.word_id for w in result.edl.shots[0].word_occurrences] == list(range(2, 29))
    assert selected.segments[0].start == result.edl.shots[0].source_in_ms / 1000
    assert selected.segments[0].end == result.edl.shots[0].source_out_ms / 1000
    assert selected.transcript_excerpt == " ".join(f"word{i}" for i in range(2, 29))
    assert {w.word_id for cue in result.captions.cues for w in cue.words} == set(range(2, 29))


@pytest.mark.parametrize(
    "start,end,reason",
    [
        (2.0, 12.0, "final_duration_out_of_bounds"),
        (float("nan"), 14.0, "invalid_source_range"),
        (-0.1, 14.0, "invalid_source_range"),
        (1.0, 21.0, "invalid_source_range"),
        (1.2, 14.44, "partial_boundary_word"),
        (1.0, 14.2, "partial_boundary_word"),
    ],
)
def test_adapter_rechecks_final_bounds_after_mutation(start, end, reason):
    with pytest.raises(ClipRejected, match=reason):
        prepare_candidate_edit(
            candidate(start, end),
            transcript(),
            source_duration_seconds=20,
            framings=[("fit_blur", 0.5)],
        )


def short_beats() -> MontageCandidate:
    # 1.44 s, 1.44 s and 10.44 s of whole words, out of episode order.
    return MontageCandidate("Beats", None, [
        MontageSegment("setup", 15.0, 16.44),
        MontageSegment("transition", 1.0, 2.44),
        MontageSegment("payoff", 3.0, 13.44),
    ], "A planned edit.", 80, {})


def test_short_beats_need_an_explicit_floor():
    inputs = dict(source_duration_seconds=20, framings=[("fit_blur", 0.5)] * 3)
    with pytest.raises(ClipRejected, match="too_short_after_repair"):
        prepare_candidate_edit(short_beats(), transcript(), **inputs)
    result = prepare_candidate_edit(
        short_beats(), transcript(), min_segment_seconds=1.0, transitions=["cut", "cut"], **inputs
    )
    assert result.qc.status == "pass"
    assert [s.role for s in result.edl.shots] == ["hook", "bridge", "payoff"]


async def test_a_written_hook_is_burned_and_recorded(monkeypatch, tmp_path):
    output = tmp_path / "clip.mp4"

    async def render(**kwargs):
        output.write_bytes(b"verified fixture output")

    monkeypatch.setattr(clip_render, "render_compiled_edl", render)
    monkeypatch.setattr(clip_render, "validate_rendered_clip", AsyncMock(
        return_value=RenderQualityReport(True, [], 13.44, 13.44, True, -18, 120)))
    result = await render_prepared_candidate(
        prepared=prepared(), source="source.mp4", transcript=transcript(),
        out_path=str(output), source_sha256="a" * 64,
        hook_text="Ils ont tout perdu\nPuis un client revient",
    )
    # One uncut shot: the hook stays for the time to read it.
    written = [line for line in output.with_suffix(".ass").read_text().splitlines()
               if line.startswith("Dialogue: 2,0:00:00.00,0:00:02.50,CFOpeningHook")]
    assert [line.rsplit("}", 1)[1] for line in written] == [
        "Ils ont tout perdu", "Puis un client revient"]
    manifest = json.loads(Path(result.manifest_path).read_text())
    assert manifest["hook_overlay"] == {
        "text": "Ils ont tout perdu\nPuis un client revient", "seconds": 2.5, "face": None}


def test_the_hook_knows_which_faces_it_is_shown_over():
    # Two cameras while it is up, a third one long after: only the first two count, at
    # the closest zoom of the shot.
    cameras = (
        CropSpan(((1000, 0.5),), (0.5, 0.40), 0.20),
        CropSpan(((2000, 0.5),), (0.5, 0.30), 0.20),
        CropSpan(((9000, 0.5),), (0.5, 0.10), 0.20),
    )
    edit = prepare_candidate_edit(
        candidate(), transcript(), source_duration_seconds=20, framings=[("face_crop", 0.5)],
        tracks=[cameras], treatments=[ShotTreatment(zooms=(ZoomKey(20, 1.25, 0),))],
    )
    hook = clip_render._hook_overlay(edit, "Il a tout perdu")
    # A face of 0.25 once zoomed: 0.075 of it above the highest eyes, 0.175 under the
    # lowest ones, and 0.02 of margin.
    assert hook["face"] == (round(1920 * 0.205), round(1920 * 0.595))


def test_nobody_on_screen_leaves_the_hook_where_it_is():
    empty = (CropSpan(((1000, 0.5),), (0.5, 0.4)),)
    edit = prepare_candidate_edit(
        candidate(), transcript(), source_duration_seconds=20, framings=[("face_crop", 0.5)],
        tracks=[empty],
    )
    assert clip_render._hook_overlay(edit, "Il a tout perdu")["face"] is None


async def test_renderer_failure_never_retries_without_required_captions(monkeypatch, tmp_path):
    render = AsyncMock(side_effect=FFmpegError("encoder failed"))
    monkeypatch.setattr(clip_render, "render_compiled_edl", render)
    with pytest.raises(ClipRejected, match="render_failed"):
        await render_prepared_candidate(
            prepared=prepared(),
            source="source.mp4",
            transcript=transcript(),
            out_path=str(tmp_path / "clip.mp4"),
            source_sha256="0" * 64,
        )
    assert render.await_count == 1
    assert render.call_args.kwargs["subtitles_path"].endswith(".ass")


async def test_empty_caption_plan_cannot_be_delivered(monkeypatch, tmp_path):
    plan = prepared()
    plan = replace(plan, captions=replace(plan.captions, cues=()))
    render = AsyncMock()
    monkeypatch.setattr(clip_render, "render_compiled_edl", render)
    with pytest.raises(ClipRejected, match="missing_required_captions"):
        await render_prepared_candidate(
            prepared=plan,
            source="source.mp4",
            transcript=transcript(),
            out_path=str(tmp_path / "clip.mp4"),
            source_sha256="0" * 64,
        )
    render.assert_not_awaited()


async def test_manifest_binds_output_captions_source_and_word_occurrences(monkeypatch, tmp_path):
    output = tmp_path / "clip.mp4"
    plan = prepared()

    async def render(**kwargs):
        output.write_bytes(b"verified fixture output")

    quality = RenderQualityReport(True, [], 13.44, 13.44, True, -18, 120)
    monkeypatch.setattr(clip_render, "render_compiled_edl", render)
    monkeypatch.setattr(clip_render, "validate_rendered_clip", AsyncMock(return_value=quality))
    result = await render_prepared_candidate(
        prepared=plan,
        source="source.mp4",
        transcript=transcript(),
        out_path=str(output),
        source_sha256="a" * 64,
    )
    manifest = json.loads(Path(result.manifest_path).read_text())
    assert manifest["output_sha256"] == clip_render.file_sha256(str(output))
    assert manifest["captions_sha256"] == clip_render.file_sha256(str(output.with_suffix(".ass")))
    assert manifest["source_sha256"] == "a" * 64
    assert manifest["transcript_sha256"] == clip_render.transcript_sha256(transcript())
    assert {
        word["word_id"] for cue in manifest["captions"]["cues"] for word in cue["words"]
    } == set(range(2, 29))
