"""A timeline under the contract of the product: the clip, its control and its sidecar."""

import asyncio
import hashlib
import json
import shutil
import time
from pathlib import Path

import pytest

from app.pipeline import timeline_render
from app.pipeline.clip_render import ClipRejected
from app.pipeline.ffmpeg import FFmpegError
from app.pipeline.timeline_render import (
    dark_on_purpose,
    keep_rushes,
    render_timeline_candidate,
)
from app.pipeline.tracks import read_timeline, rushes, texts
from app.settings import get_settings
from tests.tracks_source import clip, ffmpeg, frames_of, make_source, picture, shown

pytestmark = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg/ffprobe not installed",
)
CARD = {"at": 1000, "until": 1800, "on": "black", "words": [{"at": 1000, "text": "écoute"}]}


@pytest.fixture(scope="module")
def numbered(tmp_path_factory) -> str:
    return make_source(tmp_path_factory.mktemp("candidate") / "numbered.mp4", thick=12)


async def deliver(raw, source, out, **more):
    return await render_timeline_candidate(
        timeline=raw, source=source, out_path=str(out), source_sha256="a" * 64, **more)


async def test_a_timeline_is_delivered_like_any_other_clip(numbered, tmp_path):
    # A third of it is dark, its last image too, and it runs at 25 frames per second: what a
    # control made for the other renderer refuses three times.
    raw = clip(3000, picture(0, 1000, 1000), picture(1000, 3000, 6000),
               cards=[CARD], blacks=[{"at": 1800, "until": 2400}, {"at": 2700, "until": 3000}])
    done = await deliver(raw, numbered, tmp_path / "new" / "clip.mp4",
                         extra_manifest={"editorial": {"why": "he says it himself"}})
    assert done.prepared is None and done.quality.ok and not done.quality.problems
    assert done.rendered_duration_seconds == pytest.approx(3.0, abs=0.05)
    assert sum(b - a for a, b in done.quality.black_intervals) > 0.15 * 3
    shown(raw, await frames_of(done.output_path), 0)

    manifest = json.loads(Path(done.manifest_path).read_text())
    assert done.manifest_path == str(tmp_path / "new" / "clip.manifest.json")
    assert manifest["renderer"] == "timeline_tracks_v1"
    assert manifest["timeline"] == raw and manifest["source_sha256"] == "a" * 64
    assert manifest["output_sha256"] == done.output_sha256 == hashlib.sha256(
        Path(done.output_path).read_bytes()).hexdigest()
    assert manifest["technical_qc"]["duration_seconds"] == done.rendered_duration_seconds
    assert manifest["editorial"] == {"why": "he says it himself"}
    # Nothing else is left in the folder of the job.
    assert sorted(p.name for p in (tmp_path / "new").iterdir()) == [
        "clip.manifest.json", "clip.mp4"]


async def test_a_wrong_timeline_is_a_refusal_that_says_everything(numbered, tmp_path):
    raw = clip(1000, picture(0, 400, 1000), picture(500, 1000, 2000, punsh=0.1))
    with pytest.raises(ClipRejected) as refused:
        await deliver(raw, numbered, tmp_path / "clip.mp4")
    code, reason = str(refused.value).split(":", 1)
    assert code == "timeline_refused"
    assert "pictures[1]: hole_between_pictures" in reason and "unknown_field" in reason
    # Past the end of the file: only seen once it is opened, and refused the same way.
    with pytest.raises(ClipRejected, match=r"timeline_refused:.*after_the_end_of_the_source"):
        await deliver(clip(1000, picture(0, 1000, 9600)), numbered, tmp_path / "clip.mp4")
    assert not list(tmp_path.iterdir())


async def test_a_step_that_fails_is_a_refusal(monkeypatch, tmp_path):
    async def stops(*_args, **_options):
        raise FFmpegError("picture 3 failed")

    monkeypatch.setattr(timeline_render, "render_timeline", stops)
    with pytest.raises(ClipRejected, match="render_failed:picture 3 failed"):
        await deliver(clip(1000, picture(0, 1000, 0)), "source.mp4", tmp_path / "clip.mp4")


@pytest.mark.parametrize("why", [
    "the job is cancelled", "the sound cannot be mixed", "a picture cannot be drawn"])
async def test_nothing_is_written_any_more_once_a_clip_is_given_up(
    numbered, tmp_path, monkeypatch, why,
):
    """Its texts are drawn in a thread, that nobody can interrupt. Left alone, it writes in the
    folder while it is deleted: `Directory not empty` was raised instead of the reason, and one
    clip that fails took the whole job with it."""
    begun, ended, draw = [], [], texts.draw
    writing = tmp_path / "writing"

    def slowly(*what):
        begun.append(1)
        writing.touch()
        time.sleep(0.3)
        image = draw(*what)
        ended.append(1)
        return image

    monkeypatch.setattr(texts, "draw", slowly)
    raw = clip(6000, picture(0, 6000, 1000), captions=[
        {"at": n * 60, "until": n * 60 + 60, "text": f"mot {n}", "y": 1240} for n in range(100)])
    if why == "the job is cancelled":
        task = asyncio.create_task(deliver(raw, numbered, tmp_path / "new" / "clip.mp4"))
        while len(begun) < 2:
            await asyncio.sleep(0.005)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    else:
        step, first = {
            "the sound cannot be mixed": (
                "loudnorm", f"until [ -e '{writing}' ]; do sleep 0.02; done"),
            "a picture cannot be drawn": ("haldclut", ":"),
        }[why]
        broken = tmp_path / "ffmpeg"
        broken.write_text(
            f'#!/bin/sh\ncase "$*" in *{step}*) {first}; echo "broken step" >&2; exit 1;; esac\n'
            f'exec {shutil.which("ffmpeg")} "$@"\n')
        broken.chmod(0o755)
        monkeypatch.setattr(get_settings(), "ffmpeg_bin", str(broken))
        with pytest.raises(ClipRejected, match=r"render_failed:.*broken step"):
            await deliver(raw, numbered, tmp_path / "new" / "clip.mp4")
    # Nobody is at work any more, and nobody starts again. The texts wait for the pictures, to
    # know what is under them: without one, none was begun.
    assert len(begun) == len(ended) < 10 and bool(begun) == (why != "a picture cannot be drawn")
    was = len(begun)
    await asyncio.sleep(0.4)
    assert len(begun) == was
    assert not list((tmp_path / "new").iterdir())


async def test_a_clip_that_goes_dark_by_itself_is_still_refused(tmp_path):
    source = str(tmp_path / "goes-out.mp4")
    await ffmpeg("-f", "lavfi", "-i", "color=c=gray:s=640x360:r=25:d=4,drawbox=color=black:t=fill:"
                 "enable='gte(t,1.6)'", "-f", "lavfi", "-i", "sine=frequency=440:duration=4",
                 "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", source)
    raw = clip(2400, picture(0, 2400, 0), voice=[{"at": 0, "from": 0, "to": 2400}],
               blacks=[{"at": 2200, "until": 2400}])
    # The last fifth of a second was asked for, not the half second before it.
    with pytest.raises(ClipRejected, match=r"render_qc:.*black_ending"):
        await deliver(raw, source, tmp_path / "clip.mp4")


async def test_the_sidecar_names_the_music_and_not_its_folder(numbered, tmp_path):
    music = tmp_path / "somebody" / "bed.wav"
    music.parent.mkdir()
    await ffmpeg("-f", "lavfi", "-i", "sine=frequency=220:sample_rate=48000:duration=2",
                 str(music))
    piece = {"at": 0, "from": 0, "to": 1000, "under_db": 20, "alone_db": 6}
    raw = clip(1000, picture(0, 1000, 1000), music={"file": str(music), "pieces": [piece]})
    done = await deliver(raw, numbered, tmp_path / "clip.mp4")
    written = Path(done.manifest_path).read_text()
    manifest = json.loads(written)
    assert manifest["timeline"]["music"] == {"file": "bed.wav", "pieces": [piece]}
    assert manifest["music_sha256"] == hashlib.sha256(music.read_bytes()).hexdigest()
    assert str(tmp_path) not in written and raw["music"]["file"] == str(music)
    with pytest.raises(ClipRejected, match="manifest_key_conflict:timeline"):
        await deliver(raw, numbered, tmp_path / "clip.mp4", extra_manifest={"timeline": {}})


async def test_the_sidecar_has_what_makes_the_clip_again(numbered, tmp_path):
    """Two clips of a job share a folder, and nothing is left there but what is said."""
    camera = tmp_path / "camera.mov"
    await ffmpeg("-i", numbered, "-c:v", "copy", "-c:a", "pcm_s16le", str(camera))
    raw = clip(1000, picture(0, 1000, 5000), voice=[{"at": 0, "from": 3000, "to": 4000}])
    job = tmp_path / "job"
    for name, source, voice in (("1", numbered, "copied"), ("2", str(camera), "re-encoded")):
        done = await deliver(raw, source, job / f"{name}.mp4")
        for _ in range(2):                                  # asked again, it says the same
            kept = Path(await keep_rushes(done, timeline=raw, source=source))
        assert kept == job / f"{name}.rushes{Path(source).suffix}"
        written = json.loads(Path(done.manifest_path).read_text())
        assert written["timeline"] == raw                   # the one of the episode stays
        again = written["rushes"].pop("timeline")
        assert written["rushes"] == {
            "file": kept.name, "bytes": kept.stat().st_size, "voice": voice}
        if voice == "copied":
            second = await deliver(again, str(kept), tmp_path / "again.mp4")
            assert second.output_sha256 == done.output_sha256
    assert sorted(path.name for path in job.iterdir()) == [
        "1.manifest.json", "1.mp4", "1.rushes.mp4", "2.manifest.json", "2.mp4", "2.rushes.mov"]


async def test_the_rushes_do_not_say_where_the_music_was(numbered, tmp_path, monkeypatch):
    raw = clip(1000, picture(0, 1000, 5000))
    done = await deliver(raw, numbered, tmp_path / "clip.mp4")

    async def packed(line, source, folder):
        Path(folder, "rushes.mp4").write_bytes(b"1234")
        return f"{folder}/rushes.mp4", {**line, "music": {"file": str(tmp_path / "bed.wav")}}

    monkeypatch.setattr(timeline_render, "pack", packed)
    await keep_rushes(done, timeline=raw, source=numbered)
    written = Path(done.manifest_path).read_text()
    assert json.loads(written)["rushes"]["timeline"]["music"] == {"file": "bed.wav"}
    assert str(tmp_path) not in written


@pytest.mark.parametrize("error", [FFmpegError, OSError, ValueError])
async def test_a_clip_stays_good_without_its_rushes(numbered, tmp_path, monkeypatch, error):
    raw = clip(1000, picture(0, 1000, 5000))
    done = await deliver(raw, numbered, tmp_path / "clip.mp4")
    before = Path(done.manifest_path).read_bytes()

    async def fails(*_):
        raise error("No space left on device")

    monkeypatch.setattr(rushes, "_copy", fails)
    with pytest.raises(FFmpegError, match="No space left"):
        await keep_rushes(done, timeline=raw, source=numbered)
    assert Path(done.manifest_path).read_bytes() == before
    assert sorted(path.name for path in tmp_path.iterdir()) == ["clip.manifest.json", "clip.mp4"]


def test_what_is_dark_on_purpose():
    line = read_timeline(clip(
        3000, picture(0, 3000, 0), cards=[CARD | {"on": "face"}],
        blacks=[{"at": 1800, "until": 2000}, {"at": 2800, "until": 3000}]))
    assert dark_on_purpose(line) == [(1.0, 2.0), (2.8, 3.0)]
    assert dark_on_purpose(read_timeline(clip(1000, picture(0, 1000, 0)))) == []
