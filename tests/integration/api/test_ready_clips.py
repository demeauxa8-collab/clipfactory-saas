"""A clip can be watched as soon as it is rendered, while the next ones are being made."""

from types import SimpleNamespace

import pytest
from app.routers import clips, jobs
from app.services import storage
from fastapi import HTTPException

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def wiring(db_pool, monkeypatch):
    for module in (clips, jobs):
        monkeypatch.setattr(module, "get_pool", lambda: db_pool)
        monkeypatch.setattr(
            module.analytics, "fire_and_forget", lambda coroutine: coroutine.close()
        )
    monkeypatch.setattr(storage, "get_settings", lambda: SimpleNamespace(
        storage_backend="local", media_signing_secret="x" * 32,
        api_base_url="http://testserver", media_base_url="",
    ))


async def rendering_video(pool, account, status="rendering"):
    """Two clips asked, the first one is ready."""
    async with pool.acquire() as conn:
        job_id = str(await conn.fetchval(
            """insert into jobs (user_id, campaign_id, source_url, target_clip_count,
                                 credits_estimated, status)
               values ($1, $2, 'https://youtu.be/abcdefghijk', 2, 1, $3) returning id""",
            *account, status,
        ))
        clip_id = str(await conn.fetchval(
            """insert into clips (job_id, user_id, idx, title, start_seconds, end_seconds, r2_key)
               values ($1, $2, 0, 'Premier clip', 1, 20, 'clips/0.mp4') returning id""",
            job_id, account[0],
        ))
    return job_id, clip_id


@pytest.mark.parametrize("status", ["rendering", "queued"])
async def test_the_first_clip_is_there_before_the_last_one(db_pool, account, status):
    """``queued`` is a video of which we lost the end: it restarts, its clip stays."""
    job_id, clip_id = await rendering_video(db_pool, account, status)
    user = SimpleNamespace(user_id=str(account[0]))
    answer = await jobs.get_job(job_id, user)
    assert (answer.job.status, [clip.id for clip in answer.clips]) == (status, [clip_id])
    assert "/media/clips/0.mp4?" in (await clips.preview_clip(clip_id, user)).url
    assert "dl=clipsfactory-" in (await clips.download_clip(clip_id, user)).url


async def test_a_clip_being_made_is_still_private(db_pool, account):
    job_id, clip_id = await rendering_video(db_pool, account)
    stranger = SimpleNamespace(user_id="00000000-0000-4000-8000-00000000beef")
    for call in (jobs.get_job(job_id, stranger), clips.preview_clip(clip_id, stranger),
                 clips.download_clip(clip_id, stranger)):
        with pytest.raises(HTTPException) as refused:
            await call
        assert refused.value.status_code == 404
