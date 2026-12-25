"""One question to YouTube for all that the page of a video says. No network."""

import asyncio
import json

import pytest

from app.pipeline import ffmpeg

URL = "https://youtu.be/abcdefghijk"
CURVE = [{"start_time": 0.0, "end_time": 5.0, "value": 0.4}]
INFO = {
    "title": "La boutique qui a failli couler", "channel": "Les petits patrons",
    "channel_follower_count": 1200, "language": "fr-FR", "heatmap": CURVE,
}


@pytest.fixture
def youtube(monkeypatch):
    """What yt-dlp prints next, and how many times it was asked."""
    asked, answers = [], []

    async def run(cmd, **_):
        asked.append(cmd)
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(ffmpeg, "_run", run)
    return asked, answers


def fetch(tmp_path):
    return asyncio.run(ffmpeg.fetch_page_info(URL, str(tmp_path)))


def test_the_curve_and_the_language_come_with_the_page(tmp_path, youtube):
    asked, answers = youtube
    answers.append((0, json.dumps(INFO) + "\n", ""))
    page = fetch(tmp_path)
    assert page == {k: v for k, v in INFO.items() if k not in ("language", "heatmap")}
    assert "--skip-download" in asked[0] and asked[0][-1] == URL
    assert asyncio.run(ffmpeg.fetch_audience_heatmap(URL, str(tmp_path))) == CURVE
    assert asyncio.run(ffmpeg.fetch_source_language(URL, str(tmp_path))) == "fr"
    assert len(asked) == 1, "nobody asks YouTube a second time"


def test_a_video_without_a_curve_is_not_asked_for_one_again(tmp_path, youtube):
    asked, answers = youtube
    answers.append((0, json.dumps({**INFO, "heatmap": None}), ""))
    fetch(tmp_path)
    assert asyncio.run(ffmpeg.fetch_audience_heatmap(URL, str(tmp_path))) is None
    assert len(asked) == 1


@pytest.mark.parametrize(
    "answer",
    [(1, "", "blocked"), (0, "NA", ""), (0, "[]", ""), ffmpeg.FFmpegError("subprocess timed out")],
)
def test_a_page_that_cannot_be_read_stops_nothing(tmp_path, youtube, answer):
    asked, answers = youtube
    answers += [answer, (0, "fr\n", "")]
    assert fetch(tmp_path) == {}
    assert not list(tmp_path.iterdir()), "a failure is not remembered as an answer"
    assert asyncio.run(ffmpeg.fetch_source_language(URL, str(tmp_path))) == "fr"
    assert len(asked) == 2


def test_what_was_already_there_stays(tmp_path, youtube):
    """A frozen source comes with its own curve and language."""
    _, answers = youtube
    answers.append((0, json.dumps(INFO), ""))
    (tmp_path / ffmpeg.LANGUAGE_CACHE_FILENAME).write_text(json.dumps({"language": "en"}))
    fetch(tmp_path)
    assert asyncio.run(ffmpeg.fetch_source_language(URL, str(tmp_path))) == "en"
