from uuid import uuid4

import pytest
from app.auth import CurrentUser
from app.routers import clips, jobs

pytestmark = pytest.mark.asyncio


async def seen_directly(conn, user_id):
    """What the site's pages read: the table itself, under row level security."""
    async with conn.transaction():
        await conn.execute("set local role authenticated")
        await conn.fetchval("select set_config('request.jwt.claim.sub', $1, true)", user_id)
        return await conn.fetchval("select count(*) from clips")


async def test_a_ready_clip_is_seen_by_its_owner_only_before_the_video_ends(
    db_pool, account, monkeypatch
):
    """A clip row exists once its file is stored, and a ready clip is never taken back."""
    user = CurrentUser(str(account[0]), None, "authenticated")
    monkeypatch.setattr(clips, "get_pool", lambda: db_pool)
    monkeypatch.setattr(jobs, "get_pool", lambda: db_pool)
    monkeypatch.setattr(
        clips, "presigned_get_url", lambda *args, **kwargs: "https://example.com/clip"
    )
    monkeypatch.setattr(
        clips.analytics, "fire_and_forget", lambda coroutine: coroutine.close()
    )
    async with db_pool.acquire() as conn:
        job_id = await conn.fetchval(
            """insert into jobs (user_id, source_url, target_clip_count,
            credits_estimated, status) values ($1, 'https://youtu.be/test', 3, 1, 'rendering')
            returning id""",
            account[0],
        )
        clip_id = await conn.fetchval(
            """insert into clips (job_id, user_id, idx, start_seconds,
            end_seconds, r2_key) values ($1, $2, 0, 0, 14, 'attempt/0.mp4') returning id""",
            job_id,
            account[0],
        )
        for status in ("rendering", "queued", "completed"):
            await conn.execute("update jobs set status = $2 where id = $1", job_id, status)
            assert await seen_directly(conn, user.user_id) == 1
            assert await seen_directly(conn, str(uuid4())) == 0
            assert len((await jobs.get_job(str(job_id), user)).clips) == 1
    assert (
        await clips.download_clip(str(clip_id), user)
    ).url == "https://example.com/clip"
