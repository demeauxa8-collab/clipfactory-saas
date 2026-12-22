"""Delivery finish: two-pass loudnorm to -14 LUFS / -1 dBTP, High profile, 192 kb/s."""

import asyncio
import json
import shutil

import pytest

from app.models import Transcript, TranscriptWord
from app.pipeline import ffmpeg
from app.pipeline.edl import EditIntentPlan, EditShotIntent, compile_edit_intent

LOUDNORM_STDERR = """[Parsed_loudnorm_3 @ 0x14be04c40]
{
	"input_i" : "-27.33",
	"input_tp" : "-6.36",
	"input_lra" : "4.30",
	"input_thresh" : "-37.63",
	"output_i" : "-14.43",
	"output_tp" : "-1.50",
	"output_lra" : "3.00",
	"output_thresh" : "-24.70",
	"normalization_type" : "dynamic",
	"target_offset" : "0.43"
}
"""


def test_first_pass_measurement_is_parsed():
    measured = ffmpeg.parse_loudnorm_measurement("noise\n" + LOUDNORM_STDERR)
    assert measured == ffmpeg.LoudnessMeasurement(-27.33, -6.36, 4.30, -37.63, 0.43)
    second = ffmpeg.two_pass_loudnorm_filter(measured)
    assert second == (
        "loudnorm=I=-14:TP=-1:LRA=11:measured_I=-27.33:measured_TP=-6.36"
        ":measured_LRA=4.3:measured_thresh=-37.63:offset=0.43:linear=true"
    )


@pytest.mark.parametrize(
    "stderr",
    ["", "no json here", LOUDNORM_STDERR.replace('"-27.33"', '"-inf"')],
)
def test_silence_or_missing_measurement_gives_no_second_pass(stderr):
    assert ffmpeg.parse_loudnorm_measurement(stderr) is None


def test_single_pass_fallback_targets_the_same_loudness():
    assert ffmpeg.LOUDNORM_FILTER == "loudnorm=I=-14:TP=-1:LRA=11"
    assert "-profile:v" in ffmpeg.DELIVERY_X264_ARGS
    args = dict(zip(ffmpeg.DELIVERY_X264_ARGS[::2], ffmpeg.DELIVERY_X264_ARGS[1::2], strict=True))
    assert args["-profile:v"] == "high" and args["-crf"] == "18"
    assert dict(zip(ffmpeg.DELIVERY_AAC_ARGS[::2], ffmpeg.DELIVERY_AAC_ARGS[1::2],
                    strict=True))["-b:a"] == "192k"


def test_ebur128_summary_is_parsed():
    summary = """[Parsed_ebur128_2 @ 0x1] Summary:

  Integrated loudness:
    I:         -14.1 LUFS
    Threshold: -24.3 LUFS

  True peak:
    Peak:       -1.2 dBFS
"""
    assert ffmpeg._parse_ebur128_summary(summary) == (-14.1, -1.2)
    assert ffmpeg._parse_ebur128_summary("") == (None, None)


@pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None, reason="ffmpeg required"
)
def test_real_render_lands_on_target_loudness_with_the_delivery_encode(tmp_path):
    async def run():
        source = tmp_path / "quiet.mp4"
        proc = await asyncio.create_subprocess_exec(
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "testsrc=size=640x360:rate=30:duration=20",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=20",
            "-af", "volume=-30dB", "-shortest", "-c:v", "libx264", "-preset", "ultrafast",
            "-pix_fmt", "yuv420p", "-c:a", "aac", str(source),
        )
        assert await proc.wait() == 0
        words = [TranscriptWord(f"w{i}", i * 0.5, i * 0.5 + 0.45) for i in range(40)]
        transcript = Transcript(" ".join(w.word for w in words), words)
        edl = compile_edit_intent(
            EditIntentPlan("2.0", "thesis", (
                EditShotIntent(shot_id="a", role="hook", from_word_id=2, to_word_id=12),
                EditShotIntent(shot_id="b", role="payoff", from_word_id=20, to_word_id=30),
            )),
            transcript, source_duration_ms=20_000, width=360, height=640,
        )
        log: dict = {}
        out = tmp_path / "clip.mp4"
        await ffmpeg.render_compiled_edl(
            source=str(source), edl=edl, transcript=transcript, out_path=str(out),
            render_log=log,
        )
        quality = await ffmpeg.validate_rendered_clip(
            path=str(out), expected_duration_seconds=edl.duration_frames / edl.fps,
        )
        proc = await asyncio.create_subprocess_exec(
            "ffprobe", "-v", "error", "-show_streams", "-of", "json", str(out),
            stdout=asyncio.subprocess.PIPE,
        )
        streams = json.loads((await proc.communicate())[0])["streams"]
        return log, quality, streams

    log, quality, streams = asyncio.run(run())
    assert log["loudnorm"]["mode"] == "two_pass"
    assert log["loudnorm"]["measurement"]["input_i"] < -25  # the quiet source
    assert quality.integrated_lufs == pytest.approx(-14.0, abs=1.0)
    assert quality.true_peak_dbfs <= -0.7
    video = next(s for s in streams if s["codec_type"] == "video")
    audio = next(s for s in streams if s["codec_type"] == "audio")
    assert video["profile"] == "High"
    assert 150_000 <= int(audio["bit_rate"]) <= 200_000
