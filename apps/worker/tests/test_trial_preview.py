"""The copy a trial account watches: whole, smaller, and marked where it cannot be cropped."""

import shutil
import subprocess

import pytest

from app.pipeline.ffmpeg import FFmpegError, probe_media
from app.pipeline.trial_preview import render_trial_preview

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg required"),
]


def ffmpeg(*args: str) -> bytes:
    return subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args],
        check=True, capture_output=True,
    ).stdout


def lit_pixels(path, band_top: int) -> float:
    """Share of clearly lit pixels in a 160-pixel band of a 720x1280 picture."""
    grey = ffmpeg(
        "-ss", "1", "-i", str(path), "-frames:v", "1",
        "-vf", f"crop=720:160:0:{band_top}", "-f", "rawvideo", "-pix_fmt", "gray", "-",
    )
    return sum(value > 90 for value in grey) / len(grey)


async def test_the_preview_is_the_whole_clip_smaller_and_marked(tmp_path):
    clip, preview = tmp_path / "clip_0.mp4", tmp_path / "clip_0.preview.mp4"
    ffmpeg(
        "-f", "lavfi", "-i", "color=c=0x202020:s=1080x1920:r=30:d=2.5",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=2.5",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", str(clip),
    )
    original = clip.read_bytes()

    await render_trial_preview(str(clip), str(preview))

    made = await probe_media(str(preview))
    assert (made.width, made.height, made.has_audio) == (720, 1280, True)
    assert made.duration_seconds == pytest.approx(2.5, abs=0.1)
    # The mark crosses the middle of the picture, and only it.
    assert lit_pixels(preview, 560) > 0.02
    assert lit_pixels(preview, 100) == lit_pixels(preview, 1000) == 0
    assert clip.read_bytes() == original


async def test_a_preview_that_cannot_be_made_is_an_error(tmp_path):
    broken = tmp_path / "clip_0.mp4"
    broken.write_bytes(b"not a video")
    with pytest.raises(FFmpegError):
        await render_trial_preview(str(broken), str(tmp_path / "clip_0.preview.mp4"))
