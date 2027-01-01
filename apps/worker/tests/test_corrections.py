"""One film, then the same film with a word put right: made from its rushes, once the video is gone.

Which correction is made, when, and what its owner sees meanwhile is tested on PostgreSQL
(tests/integration/worker/test_corrections.py)."""

import json
import shutil
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image, ImageChops

from app import storage
from app.models import JobContext
from app.pipeline import corrections
from app.pipeline.timeline_render import render_timeline_candidate
from app.pipeline.tracks.lettering import missing
from app.pipeline.tracks.timeline import HEIGHT, WIDTH
from app.pipeline.v4.respell import words_of
from tests.tracks_source import clip, ffmpeg, frames_of, make_source, picture

pytestmark = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg/ffprobe not installed",
)
WORD = (1000, 1400)


def caption(at, until, text):
    return {"at": at, "until": until, "text": text, "y": 1370, "size": 114, "style": "word",
            "words": [{"at": at, "text": text}]}


@pytest.fixture
def account(monkeypatch, tmp_path):
    """Whose clips can be corrected, with a folder for storage."""
    settings = corrections.get_settings().model_copy(update={
        "corrections_for": "somebody", "storage_backend": "local",
        "storage_local_dir": str(tmp_path / "stored")})
    for module in (corrections, storage):
        monkeypatch.setattr(module, "get_settings", lambda: settings)
    return "somebody"


async def test_only_the_word_is_new_in_the_film(account, tmp_path):
    source = make_source(tmp_path / "video.mp4", seconds=4)
    raw = clip(2000, picture(0, 800, 1000), picture(800, 2000, 1800), captions=[
        caption(0, 600, "chez"), caption(*WORD, "velo"), caption(1500, 1900, "merci")])
    film = await render_timeline_candidate(
        timeline=raw, source=source, out_path=str(tmp_path / "0-1.mp4"), source_sha256="a" * 64)
    ctx = JobContext(job_id="video", user_id=account, campaign={}, source_url="",
                     target_clip_count=1, workdir=str(tmp_path), run_token="first",
                     source_path=source)
    kept = await corrections.keep_rushes_of(ctx, "0-1", film, raw, None)
    assert kept.key == "rushes/somebody/video/first/0-1.mp4" and kept.words == words_of(raw)
    assert ctx.storage_bytes == (tmp_path / "stored" / kept.key).stat().st_size
    storage.upload_file(film.manifest_path, "0-1.manifest.json")
    Path(source).unlink()

    now = datetime.now(UTC)
    order = corrections.Order(
        clip_id="clip", version=1, user_id=account, job_id="video", words=kept.words, made={},
        asked={1: "Vélomiro-Établissements"}, asked_at=now, rushes_key=kept.key,
        manifest_key="0-1.manifest.json", claimed_at=now, tries=1, idx=0, marked=False)
    folder = tmp_path / "again"
    folder.mkdir()
    again = await corrections._render(order, folder, "0-1")

    said = json.loads(Path(again.manifest_path).read_text())
    assert said["correction"] == {
        "of": film.output_sha256, "words": {"1": "Vélomiro-Établissements"}}
    packets = ("-map", "0:a", "-c", "copy", "-f", "md5", "-")
    assert await ffmpeg("-i", film.output_path, *packets) == await ffmpeg(
        "-i", again.output_path, *packets)
    before, after = await frames_of(film.output_path), await frames_of(again.output_path)
    assert len(before) == len(after) == 50
    first, last = (at * 25 // 1000 for at in WORD)
    changed = [n for n, (a, b) in enumerate(zip(before, after, strict=True)) if far(a, b)]
    assert changed == [*range(first, last)]


@pytest.mark.parametrize(("text", "boxes"), [
    ("Vélomiro, l'été : 100 % ½ ß Ж Ω", ""), ("Vélo 🚀", ""), ("Vélo \U0001fffe", "\U0001fffe")])
def test_a_letter_that_cannot_be_drawn_is_known_before_the_film_is_made(text, boxes):
    assert missing(text) == boxes


def far(a: bytes, b: bytes) -> bool:
    """Letters appeared or left. What an encoder does to the frames around is a few levels."""
    one, other = (Image.frombytes("L", (WIDTH, HEIGHT), frame) for frame in (a, b))
    return sum(ImageChops.difference(one, other).histogram()[60:]) > 1000


async def test_nobody_else_keeps_anything(account, tmp_path):
    ctx = SimpleNamespace(user_id="somebody else")
    assert await corrections.keep_rushes_of(ctx, "0-1", None, {}, None) is None


async def test_a_full_disk_costs_the_correction_and_not_the_clip(monkeypatch):
    gone = []

    async def kept(*_, **__):
        return "/tmp/kept.mp4"

    def full(*_):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(corrections, "keep_rushes", kept)
    monkeypatch.setattr(corrections, "upload_file", full)
    monkeypatch.setattr(corrections, "delete_file", gone.append)
    monkeypatch.setattr(corrections, "get_settings", lambda: SimpleNamespace(
        corrects_for=lambda _: True))
    ctx = SimpleNamespace(user_id="u", job_id="j", run_token="t", source_path="s", storage_bytes=0)
    log = SimpleNamespace(warning=lambda *_, **__: None)
    assert await corrections.keep_rushes_of(ctx, "0-1", None, {}, log) is None
    assert gone == ["rushes/u/j/t/0-1.mp4"] and ctx.storage_bytes == 0
