import asyncio
import io
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw

from app.pipeline import ffmpeg, poster
from app.pipeline.poster import Face, encode, face_score


@pytest.fixture(autouse=True)
def settings(monkeypatch):
    values = SimpleNamespace(
        ffmpeg_bin="ffmpeg", ffprobe_bin="ffprobe", subprocess_timeout_seconds=60
    )
    monkeypatch.setattr(poster, "get_settings", lambda: values)
    monkeypatch.setattr(ffmpeg, "get_settings", lambda: values)


@pytest.fixture
def stored(monkeypatch):
    calls = []

    def upload(path, key, content_type):
        content = Path(path).read_bytes()
        calls.append((key, content_type, content))
        return len(content)

    monkeypatch.setattr(poster, "upload_file", upload)
    return calls


def clip(path: Path, source: str, size: str = "1080x1920") -> str:
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", source.format(size=size),
         "-pix_fmt", "yuv420p", str(path)],
        check=True,
    )
    return str(path)


def frame(path: Path, *, drawn: bool, ground: int = 120) -> Path:
    image = Image.new("RGB", (720, 1280), (ground,) * 3)
    if drawn:
        draw = ImageDraw.Draw(image)
        for x in range(0, 720, 40):
            draw.rectangle((x, 0, x + 18, 1280), fill=(230, 230, 230))
    image.save(path)
    return path


async def test_poster_is_stored_next_to_the_clip(tmp_path, stored):
    source = clip(tmp_path / "0.mp4", "testsrc2=size={size}:rate=25:duration=3")
    size = await poster.upload_poster(source, "clips/user/job/run/0.mp4")
    [(key, content_type, content)] = stored
    assert (key, content_type) == ("clips/user/job/run/0.jpg", "image/jpeg")
    assert size == len(content) < poster.MAX_BYTES
    with Image.open(io.BytesIO(content)) as image:
        assert (image.format, image.size) == ("JPEG", (360, 640))


async def test_a_very_short_clip_still_gets_a_poster(tmp_path, stored):
    source = clip(tmp_path / "0.mp4", "testsrc2=size={size}:rate=25:duration=0.2", "360x640")
    assert await poster.upload_poster(source, "0.mp4") > 0


async def test_an_unreadable_clip_never_raises(tmp_path, stored):
    broken = tmp_path / "0.mp4"
    broken.write_bytes(b"not a video")
    assert await poster.upload_poster(str(broken), "0.mp4") == 0
    assert await poster.upload_poster(str(tmp_path / "missing.mp4"), "0.mp4") == 0
    assert stored == []


async def test_a_failed_upload_never_raises(tmp_path, monkeypatch):
    source = clip(tmp_path / "0.mp4", "testsrc2=size={size}:rate=25:duration=1", "360x640")

    def refuse(*_):
        raise ConnectionError("storage down")

    monkeypatch.setattr(poster, "upload_file", refuse)
    assert await poster.upload_poster(source, "0.mp4") == 0


async def test_cancelling_the_job_is_not_swallowed(monkeypatch):
    async def cancelled(*_):
        raise asyncio.CancelledError

    monkeypatch.setattr(poster, "make_poster", cancelled)
    with pytest.raises(asyncio.CancelledError):
        await poster.upload_poster("0.mp4", "0.mp4")


@pytest.mark.parametrize("answer", [(1, "", "no Vision"), (0, "not json", ""), (0, "[]", "")])
async def test_without_faces_the_sharpest_frame_is_kept(tmp_path, monkeypatch, answer):
    async def run(*_, **__):
        return answer

    monkeypatch.setattr(poster.sys, "platform", "darwin")
    monkeypatch.setattr(poster, "_run", run)
    frames = [frame(tmp_path / "a.png", drawn=False), frame(tmp_path / "b.png", drawn=True)]
    faces = await poster._faces(frames)
    assert faces == [[], []]
    assert poster._pick_and_encode(frames, faces) == encode(Image.open(frames[1]))


async def test_other_systems_do_not_look_for_vision(tmp_path, monkeypatch):
    monkeypatch.setattr(poster.sys, "platform", "linux")
    monkeypatch.setattr(poster, "_run", None)
    assert await poster._faces([tmp_path / "a.png"]) == [[]]


def test_a_face_beats_a_sharper_frame_but_not_in_the_dark(tmp_path):
    chart = frame(tmp_path / "chart.png", drawn=True)
    talking = tmp_path / "talking.png"
    Image.linear_gradient("L").resize((720, 1280)).convert("RGB").save(talking)
    black = frame(tmp_path / "black.png", drawn=False, ground=0)
    good = [Face(0.5, 0.3, 0.5, False)]
    assert poster._pick_and_encode([chart, talking], [[], good]) == encode(Image.open(talking))
    assert poster._pick_and_encode([chart, black], [[], good]) == encode(Image.open(chart))


def test_face_score_prefers_open_eyes_then_size_then_the_middle():
    best = face_score(Face(0.5, 0.3, 0.5, False))
    assert best > face_score(Face(0.5, 0.3, 0.5, None)) > face_score(Face(0.5, 0.3, 0.5, True))
    assert best > face_score(Face(0.5, 0.08, 0.5, False))
    assert best > face_score(Face(0.5, 0.3, 0.05, False)) > 0
    assert face_score(Face(-1, 0.3, 0.5, False)) == 0


def test_encode_stays_under_the_limit_on_the_worst_picture():
    noise = Image.effect_noise((1080, 1920), 120)
    assert len(encode(noise)) < poster.MAX_BYTES


@pytest.mark.skipif(sys.platform != "darwin", reason="Vision only exists on macOS")
async def test_the_vision_script_runs_on_a_mac(tmp_path):
    code, out, err = await ffmpeg._run(
        ["/usr/bin/osascript", "-l", "JavaScript", "-e", poster._FACES_SCRIPT,
         str(frame(tmp_path / "a.png", drawn=True)), str(tmp_path / "missing.png")]
    )
    assert (code, out.strip()) == (0, "[[],[]]"), err[-300:]
