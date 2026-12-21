import sys

import pytest

from app.models import Transcript, TranscriptWord
from app.pipeline.effects.faces import FaceBox
from app.pipeline.effects.overlays import OverlayAsset
from app.pipeline.effects.punch import PayoffWindow, plan_punches
from app.pipeline.effects.render import (
    LabRenderError,
    compile_lab_edit,
    probe_source,
    render_lab_variant,
    run_media,
)
from app.pipeline.effects.settings import EffectsSettings
from app.pipeline.effects.timing import WordSelection, plan_timing


def test_real_edl_baseline_and_effects_are_single_encode_and_playable(tmp_path):
    settings = EffectsSettings(punch_supersample=1)
    source = tmp_path / "source.mp4"
    run_media(
        [
            settings.ffmpeg_bin,
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=s=640x360:r=30:d=4",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=4",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-c:a",
            "aac",
            "-shortest",
            str(source),
        ],
        settings,
    )
    t = Transcript(
        "", [TranscriptWord("mot", i, i + 0.45) for i in [0, 0.5, 1, 1.5, 2, 2.5, 3, 3.5]]
    )
    selections = (WordSelection(0, 7, (5, 6, 7)),)
    timing = plan_timing(t, selections, settings)
    edl = compile_lab_edit(timing, selections, t, 4, settings)
    punches = plan_punches((PayoffWindow(2, 3, FaceBox(0.3, 0.2, 0.3, 0.3)),), 4, settings)
    for pack in (False, True):
        output = tmp_path / f"{pack}.mp4"
        result = render_lab_variant(
            source=source,
            transcript=t,
            edl=edl,
            output=output,
            settings=settings,
            pack=pack,
            punches=punches,
        )
        assert result["dimensions"] == [1080, 1920]
        assert result["render_seconds"] > 0
        assert (
            result["effect_counts"]["caption_pop_groups"] > 0
            if pack
            else result["effect_counts"]["caption_pop_groups"] == 0
        )
        assert result["duration_s"] == pytest.approx(edl.duration_frames / 30, abs=0.12)
        assert probe_source(output, settings)["has_audio"]
        run_media(
            [settings.ffmpeg_bin, "-v", "error", "-i", str(output), "-f", "null", "-"], settings
        )

    with pytest.raises(ValueError, match="overlay_overlaps_required_captions"):
        render_lab_variant(
            source=source,
            transcript=t,
            edl=edl,
            output=tmp_path / "conflict.mp4",
            settings=settings,
            pack=True,
            overlays=(OverlayAsset(tmp_path / "unread.png", 90, 1420, 900, 200, 0, 3),),
        )


def test_process_and_input_failures(tmp_path):
    settings = EffectsSettings(subprocess_timeout_s=0.02)
    with pytest.raises(LabRenderError, match="timeout"):
        run_media([sys.executable, "-c", "import time; time.sleep(2)"], settings)
    with pytest.raises(LabRenderError, match="failed"):
        run_media([sys.executable, "-c", "raise SystemExit(3)"], EffectsSettings())
    with pytest.raises(FileNotFoundError):
        probe_source(tmp_path / "missing.mp4", settings)
