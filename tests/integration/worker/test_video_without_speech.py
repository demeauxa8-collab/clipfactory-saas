"""ClipFactory picks moments on what is said: a video where nobody speaks gets a clear answer."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from app.models import Transcript
from app.pipeline import runner
from app.pipeline.transcribe import NoSpeechError

from test_runner_delivery import new_job, offline_pipeline  # noqa: F401 - fixture

pytestmark = pytest.mark.asyncio


async def ending(pool, job_id):
    async with pool.acquire() as conn:
        job = await conn.fetchrow(
            "select status::text, error_code, error_message, credits_charged from jobs where id = $1",
            job_id,
        )
        moves = await conn.fetch("select reason::text from credit_ledger where job_id = $1", job_id)
    return job, [move["reason"] for move in moves]


def source(**streams):
    probe = {"has_audio": True, "has_video": True, "width": 1280, "height": 720,
             "video_fps": 30.0, "duration_seconds": 121.0, "video_duration_seconds": None}
    return AsyncMock(return_value=SimpleNamespace(**{**probe, **streams}))


async def test_a_silent_file_costs_nothing_and_is_not_blamed_on_us(
    db_pool, account, offline_pipeline, monkeypatch  # noqa: F811
):
    monkeypatch.setattr(runner, "probe_media", source(has_audio=False))
    job_id = await new_job(db_pool, account)
    await runner.run_job(db_pool, job_id)
    job, moves = await ending(db_pool, job_id)
    assert (job["status"], job["error_code"], job["credits_charged"]) == ("failed", "no_speech", 0)
    assert moves == []  # known before anything is reserved
    runner.transcribe.assert_not_awaited()


async def test_a_file_without_picture_is_refused_before_the_analysis(
    db_pool, account, offline_pipeline, monkeypatch  # noqa: F811
):
    monkeypatch.setattr(runner, "probe_media", source(has_video=False))
    job_id = await new_job(db_pool, account)
    await runner.run_job(db_pool, job_id)
    job, moves = await ending(db_pool, job_id)
    assert (job["status"], job["error_code"], moves) == ("failed", "probe_failed", [])


@pytest.mark.parametrize(
    "heard",
    [AsyncMock(side_effect=NoSpeechError()), AsyncMock(return_value=Transcript(text="", words=[]))],
    ids=["refused by the model", "empty transcript"],
)
async def test_music_without_a_word_is_refunded_and_explained(
    db_pool, account, offline_pipeline, monkeypatch, heard  # noqa: F811
):
    monkeypatch.setattr(runner, "transcribe", heard)
    job_id = await new_job(db_pool, account)
    await runner.run_job(db_pool, job_id)
    job, moves = await ending(db_pool, job_id)
    assert (job["status"], job["error_code"], job["credits_charged"]) == ("failed", "no_speech", 0)
    assert sorted(moves) == ["job_debit", "job_refund"]
