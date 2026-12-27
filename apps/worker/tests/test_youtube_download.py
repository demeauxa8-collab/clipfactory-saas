import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.pipeline import ffmpeg
from app.pipeline.job_state import JobStateError

URL = "https://www.youtube.com/watch?v=example"


@pytest.mark.asyncio
async def test_download_retries_with_another_format_after_403(tmp_path, monkeypatch):
    monkeypatch.setattr(
        ffmpeg,
        "get_settings",
        lambda: SimpleNamespace(yt_dlp_bin="yt-dlp", yt_dlp_cookies_from_browser=""),
    )
    (tmp_path / "source.mp4.part").write_bytes(b"unfinished")
    commands = []

    async def fake_run(cmd):
        commands.append(cmd)
        if len(commands) == 1:
            (tmp_path / "source.f136.mp4").write_bytes(b"partial video")
            return 1, "", "HTTP Error 403: Forbidden"
        (tmp_path / "source.mp4").write_bytes(b"finished video")
        return 0, "", ""

    monkeypatch.setattr(ffmpeg, "_run", fake_run)
    path = await ffmpeg.yt_dlp_download(URL, str(tmp_path), max_minutes=30)

    assert path == str((tmp_path / "source.mp4").resolve())
    assert len(commands) == 2
    assert "vcodec^=avc1" in commands[0][2]
    assert "vcodec^=avc1" not in commands[1][2]
    assert not (tmp_path / "source.mp4.part").exists()
    assert not (tmp_path / "source.f136.mp4").exists()


def _settings(**overrides):
    values = {"yt_dlp_bin": "yt-dlp", "yt_dlp_cookies_from_browser": "", "source_max_height": 1080}
    values.update(overrides)
    return SimpleNamespace(**values)


@pytest.mark.asyncio
async def test_download_requests_1080p_by_default(tmp_path, monkeypatch):
    monkeypatch.setattr(ffmpeg, "get_settings", lambda: _settings())
    commands = []

    async def fake_run(cmd):
        commands.append(cmd)
        (tmp_path / "source.mp4").write_bytes(b"finished video")
        return 0, "", ""

    monkeypatch.setattr(ffmpeg, "_run", fake_run)
    await ffmpeg.yt_dlp_download(URL, str(tmp_path), max_minutes=30)

    selector = commands[0][commands[0].index("-f") + 1]
    assert "height<=1080" in selector
    assert "height<=720" not in selector
    assert selector.startswith("bv*[height<=1080][vcodec^=avc1][ext=mp4]+ba[ext=m4a]")


def test_source_height_cap_is_configurable_and_bounded():
    first, second = ffmpeg.yt_dlp_format_selectors(720)
    assert "height<=720" in first and "height<=1080" not in first
    assert "vcodec^=avc1" not in second
    with pytest.raises(ValueError):
        ffmpeg.yt_dlp_format_selectors(4320)


@pytest.mark.parametrize(
    ("stderr", "category"),
    [
        ("ERROR: [youtube] abc: Sign in to confirm you’re not a bot. Use --cookies",  # noqa: RUF001
         "bot_check"),
        ("ERROR: unable to write data: [Errno 28] No space left on device", "disk_full"),
        ("ERROR: [youtube] abc: Private video. Sign in if you've been granted access",
         "login_required"),
        ("ERROR: [youtube] abc: Sign in to confirm your age. This video may be inappropriate",
         "login_required"),
        ("ERROR: [youtube] abc: Video unavailable. This video has been removed by the uploader",
         "unavailable"),
        ("ERROR: [youtube] abc: The uploader has not made this video available in your country",
         "geo_restricted"),
        ("ERROR: unable to download video data: HTTP Error 403: Forbidden", "http_403"),
        ("ERROR: unable to download video data: HTTP Error 429: Too Many Requests", "rate_limited"),
        ("ERROR: [youtube] abc: This live event will begin in 3 hours.", "live_or_premiere"),
        ("ERROR: [youtube] abc: Requested format is not available. Use --list-formats",
         "format_unavailable"),
        ("ERROR: [generic] Unsupported URL: https://example.com/x", "unsupported_url"),
        ("ERROR: Unable to download webpage: <urlopen error timed out>", "network"),
        ("ERROR: something new and strange", "unknown"),
        ("", "unknown"),
    ],
)
def test_download_errors_are_classified(stderr, category):
    assert ffmpeg.classify_yt_dlp_error(stderr) == category


@pytest.mark.asyncio
async def test_failed_download_carries_category_and_last_error_line(tmp_path, monkeypatch):
    monkeypatch.setattr(ffmpeg, "get_settings", lambda: _settings())
    stderr = (
        "WARNING: [youtube] cookies are no longer valid\n"
        "ERROR: [youtube] abc: Sign in to confirm you’re not a bot. Use --cookies-from-browser\n"  # noqa: RUF001
    )

    async def fake_run(cmd):
        return 1, "", stderr

    monkeypatch.setattr(ffmpeg, "_run", fake_run)
    with pytest.raises(ffmpeg.YtDlpError) as raised:
        await ffmpeg.yt_dlp_download(URL, str(tmp_path), max_minutes=30)
    assert raised.value.category == "bot_check"
    assert str(raised.value).startswith("[bot_check] yt-dlp: [youtube] abc: Sign in")
    assert "WARNING" not in str(raised.value)
    assert "cookies are no longer valid" in raised.value.stderr_tail


@pytest.mark.asyncio
async def test_first_attempt_diagnosis_survives_an_unhelpful_second_error(tmp_path, monkeypatch):
    monkeypatch.setattr(ffmpeg, "get_settings", lambda: _settings())
    answers = iter([(1, "", "ERROR: HTTP Error 403: Forbidden"), (1, "", "ERROR: boom")])

    async def fake_run(cmd):
        return next(answers)

    monkeypatch.setattr(ffmpeg, "_run", fake_run)
    with pytest.raises(ffmpeg.YtDlpError) as raised:
        await ffmpeg.yt_dlp_download(URL, str(tmp_path), max_minutes=30)
    assert raised.value.category == "http_403"


@pytest.mark.asyncio
async def test_stalled_download_is_categorised_as_timeout(tmp_path, monkeypatch):
    monkeypatch.setattr(ffmpeg, "get_settings", lambda: _settings())

    async def fake_run(cmd):
        raise ffmpeg.FFmpegError("yt-dlp timed out after 900s")

    monkeypatch.setattr(ffmpeg, "_run", fake_run)
    with pytest.raises(ffmpeg.YtDlpError) as raised:
        await ffmpeg.yt_dlp_download(URL, str(tmp_path), max_minutes=30)
    assert raised.value.category == "timeout"


def test_default_yt_dlp_is_the_pinned_one_installed_next_to_python(tmp_path, monkeypatch):
    from app import settings as settings_module

    venv_bin = tmp_path / "venv-bin"
    venv_bin.mkdir()
    (venv_bin / "yt-dlp").write_text("#!/bin/sh\n")
    monkeypatch.setattr(settings_module.sys, "executable", str(venv_bin / "python"))
    assert settings_module._bundled_tool("yt-dlp") == str(venv_bin / "yt-dlp")
    # Outside an environment that ships it, the PATH lookup is kept.
    monkeypatch.setattr(settings_module.sys, "executable", str(tmp_path / "python"))
    assert settings_module._bundled_tool("yt-dlp") == "yt-dlp"


@pytest.mark.asyncio
async def test_download_never_skips_the_parts_it_could_not_fetch(tmp_path, monkeypatch):
    """yt-dlp's default leaves holes in the video: the picture freezes, the sound drifts."""
    monkeypatch.setattr(ffmpeg, "get_settings", lambda: _settings())
    commands = []

    async def fake_run(cmd):
        commands.append(cmd)
        (tmp_path / "source.mp4").write_bytes(b"finished video")
        return 0, "", ""

    monkeypatch.setattr(ffmpeg, "_run", fake_run)
    await ffmpeg.yt_dlp_download(URL, str(tmp_path), max_minutes=30)
    assert "--abort-on-unavailable-fragments" in commands[0]


@pytest.mark.asyncio
async def test_a_cut_off_file_is_recognised_behind_its_full_length(tmp_path):
    whole = tmp_path / "whole.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=160x90:r=10:d=20",
         "-f", "lavfi", "-i", "sine=d=12", "-c:v", "libx264", "-preset", "ultrafast",
         "-c:a", "aac", "-movflags", "+faststart", str(whole)],
        check=True,
    )
    cut = tmp_path / "cut.mp4"
    cut.write_bytes(whole.read_bytes()[: whole.stat().st_size * 6 // 10])
    probe = await ffmpeg.probe_media(str(cut))
    assert probe.duration_seconds == pytest.approx(20, abs=0.2)  # what the file says of itself
    assert await ffmpeg.is_cut_off(str(cut), probe)
    # A sound track shorter than the picture is not a cut-off file.
    assert not await ffmpeg.is_cut_off(str(whole), await ffmpeg.probe_media(str(whole)))


@pytest.fixture
def site(tmp_path, monkeypatch):
    """A video site on this machine, for the real yt-dlp: what it says, not what we think it says.

    ``/<minutes>.m3u8`` is a finished video of that length, ``/live.m3u8`` one still on air.
    """
    segment = tmp_path / "segment.ts"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=160x90:r=10:d=1",
         "-f", "lavfi", "-i", "sine=d=1", "-c:v", "libx264", "-preset", "ultrafast",
         "-c:a", "aac", str(segment)],
        check=True,
    )
    fetched = []

    class Site(BaseHTTPRequestHandler):
        def do_GET(self):
            name = self.path.strip("/").removesuffix(".m3u8")
            if self.path.endswith(".ts"):
                fetched.append(self.path)
                body = segment.read_bytes()
            elif name == "live":
                body = b"#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\n0.ts\n"
            else:
                body = (f"#EXTM3U\n#EXT-X-TARGETDURATION:60\n#EXTINF:{float(name) * 60},\n0.ts\n"
                        "#EXT-X-ENDLIST\n").encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.send_header(
                "Content-Type",
                "video/mp2t" if self.path.endswith(".ts") else "application/vnd.apple.mpegurl",
            )
            self.end_headers()
            if self.command == "GET":
                self.wfile.write(body)

        do_HEAD = do_GET

        def log_message(self, *_):
            pass

    # Followed by mistake, the stream would go on until the longest time a command may take.
    settings = ffmpeg.get_settings().model_copy(update={"subprocess_timeout_seconds": 20.0})
    monkeypatch.setattr(ffmpeg, "get_settings", lambda: settings)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield SimpleNamespace(url=f"http://127.0.0.1:{server.server_port}", fetched=fetched)
    server.shutdown()
    server.server_close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("video", "code"), [("240", "video_too_long"), ("live", "video_not_finished")]
)
async def test_what_the_page_already_rules_out_is_never_fetched(site, tmp_path, video, code):
    with pytest.raises(JobStateError) as raised:
        await ffmpeg.yt_dlp_download(
            f"{site.url}/{video}.m3u8", str(tmp_path / "work"), max_minutes=30
        )
    assert raised.value.code == code
    assert site.fetched == []


@pytest.mark.asyncio
async def test_an_announced_video_is_asked_for_once(tmp_path, monkeypatch):
    commands = []

    async def fake_run(cmd):
        commands.append(cmd)
        return 1, "", "ERROR: [youtube] abc: Premieres in 3 hours"

    monkeypatch.setattr(ffmpeg, "_run", fake_run)
    with pytest.raises(JobStateError) as raised:
        await ffmpeg.yt_dlp_download(URL, str(tmp_path), max_minutes=30)
    assert raised.value.code == "video_not_finished"
    assert len(commands) == 1


@pytest.mark.asyncio
async def test_a_video_near_the_limit_is_measured_on_its_file(site, tmp_path):
    path = await ffmpeg.yt_dlp_download(
        f"{site.url}/30.5.m3u8", str(tmp_path / "work"), max_minutes=30
    )
    assert Path(path).stat().st_size > 0
    assert site.fetched
