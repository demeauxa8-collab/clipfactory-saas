"""A video whose worker is gone for good restarts by itself, refunded once."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from app import main
from app.attempt_journal import AttemptJournal
from app.pipeline import job_state, runner
from app.pipeline.job_state import claim_job, reserve_clips

pytestmark = pytest.mark.asyncio


async def running_attempt(pool, account, *, silent_for: str) -> tuple[str, str]:
    """A video in transcription, 3 clips reserved, last sign of life ``silent_for`` ago."""
    token = str(uuid4())
    async with pool.acquire() as conn:
        job_id = str(
            await conn.fetchval(
                """insert into jobs (user_id, campaign_id, source_url, target_clip_count,
                   credits_estimated) values ($1, $2, 'https://youtu.be/test', 3, 1) returning id""",
                *account,
            )
        )
        await claim_job(conn, job_id, token=token)
        await reserve_clips(conn, job_id=job_id, user_id=str(account[0]), token=token, asked=3)
        await conn.execute("update jobs set status = 'transcribing' where id = $1", job_id)
        # The updated_at trigger would stamp the present time over the past one.
        await conn.execute("alter table jobs disable trigger trg_jobs_updated_at")
        await conn.execute(
            "update jobs set updated_at = now() - $2::text::interval where id = $1",
            job_id,
            silent_for,
        )
        await conn.execute("alter table jobs enable trigger trg_jobs_updated_at")
    return job_id, token


async def account_state(pool, user_id, job_id):
    async with pool.acquire() as conn:
        job = await conn.fetchrow(
            "select status::text, error_code, credits_charged from jobs where id = $1", job_id
        )
        balance = await conn.fetchval(
            "select sum(delta) from credit_ledger where user_id = $1", user_id
        )
        refunds = await conn.fetchval(
            "select count(*) from credit_ledger where job_id = $1 and reason = 'job_refund'",
            job_id,
        )
    return job["status"], job["error_code"], balance, refunds


async def turn_the_loop(pool, state_dir, monkeypatch, *, seconds: float = 0.6) -> list[str]:
    """The real worker loop, against the real database, with an idle Redis queue.

    Returns the videos it started; the pipeline itself is not run.
    """
    stop = asyncio.Event()
    started: list[str] = []

    async def idle(*_args, **_kwargs):
        await asyncio.sleep(0.05)

    async def run(_pool, job_id, *, attempt_journal=None):
        started.append(job_id)
        await asyncio.sleep(seconds)

    client = SimpleNamespace(
        blpop=idle, lpush=AsyncMock(), set=AsyncMock(), aclose=AsyncMock()
    )
    monkeypatch.setattr(main, "run_job", run)
    monkeypatch.setattr(main, "get_pool", lambda: pool)
    monkeypatch.setattr(main.redis_async, "from_url", lambda *_a, **_k: client)
    with AttemptJournal(str(state_dir), str(state_dir / "work")) as journal:
        loop = asyncio.create_task(main._worker_loop(stop, journal))
        await asyncio.sleep(seconds)
        stop.set()
        await asyncio.wait_for(loop, 10)
    return started


async def test_a_video_whose_journal_is_lost_is_refunded_once_and_restarted(
    db_pool, account, tmp_path, monkeypatch
):
    # The machine restarted and the state directory did not survive.
    job_id, _ = await running_attempt(db_pool, account, silent_for="20 minutes")
    assert await account_state(db_pool, account[0], job_id) == ("transcribing", None, 7, 0)

    assert await turn_the_loop(db_pool, tmp_path, monkeypatch) == [job_id]

    assert await account_state(db_pool, account[0], job_id) == ("queued", None, 10, 1)


async def test_attempt_seen_recently_is_left_alone(db_pool, account, tmp_path, monkeypatch):
    job_id, _ = await running_attempt(db_pool, account, silent_for="1 minute")
    assert await turn_the_loop(db_pool, tmp_path, monkeypatch) == []
    assert await account_state(db_pool, account[0], job_id) == ("transcribing", None, 7, 0)


async def test_two_workers_sweeping_together_refund_once(db_pool, account):
    job_id, _ = await running_attempt(db_pool, account, silent_for="20 minutes")
    results = await asyncio.gather(
        *(job_state.end_abandoned_attempts(db_pool) for _ in range(4))
    )
    assert sorted(len(ids) for ids in results) == [0, 0, 0, 1]
    assert await account_state(db_pool, account[0], job_id) == ("queued", None, 10, 1)


async def test_an_attempt_back_in_time_keeps_its_video(db_pool, account):
    """Found silent by another worker, then alive again before that one could end it."""
    job_id, token = await running_attempt(db_pool, account, silent_for="20 minutes")
    async with db_pool.acquire() as alive, alive.transaction():
        assert await job_state.renew_lease(alive, job_id=job_id, token=token)
        other = asyncio.create_task(job_state.end_abandoned_attempts(db_pool))
        await asyncio.sleep(0.3)
        assert not other.done()  # it has found the video, and waits for its row
    assert await other == []
    assert await account_state(db_pool, account[0], job_id) == ("transcribing", None, 7, 0)


async def test_a_long_stage_keeps_renewing_its_lease(db_pool, account, tmp_path, monkeypatch):
    """One stage can outlast the lease (a long transcription): it must stay owned."""
    settings = runner.get_settings().model_copy(update={"worker_tmp_dir": str(tmp_path)})
    monkeypatch.setattr(runner, "get_settings", lambda: settings)
    monkeypatch.setattr(runner.analytics, "fire_and_forget", lambda coroutine: coroutine.close())
    monkeypatch.setattr(runner, "LEASE_RENEWAL_SECONDS", 0.05)
    entered = asyncio.Event()

    async def endless_check(_url):
        entered.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(runner, "_validate_url", endless_check)
    async with db_pool.acquire() as conn:
        job_id = str(
            await conn.fetchval(
                """insert into jobs (user_id, campaign_id, source_url, target_clip_count,
                   credits_estimated) values ($1, $2, 'https://youtu.be/test', 3, 1) returning id""",
                *account,
            )
        )
    attempt = asyncio.create_task(runner.run_job(db_pool, job_id))
    await asyncio.wait_for(entered.wait(), 5)
    async with db_pool.acquire() as conn:
        before = await conn.fetchval("select updated_at from jobs where id = $1", job_id)
        await asyncio.sleep(0.4)
        after = await conn.fetchval("select updated_at from jobs where id = $1", job_id)
    attempt.cancel()
    with pytest.raises(asyncio.CancelledError):
        await attempt
    assert after > before
    # Once the attempt is over nothing touches the row any more.
    async with db_pool.acquire() as conn:
        ended = await conn.fetchval("select updated_at from jobs where id = $1", job_id)
        await asyncio.sleep(0.2)
        assert await conn.fetchval("select updated_at from jobs where id = $1", job_id) == ended


async def test_a_worker_back_from_the_dead_cannot_deliver_a_refunded_video(db_pool, account):
    """The lease expired, the customer was refunded: the old attempt lost its right to write."""
    job_id, token = await running_attempt(db_pool, account, silent_for="20 minutes")
    assert await job_state.end_abandoned_attempts(db_pool) == [job_id]
    async with db_pool.acquire() as conn:
        assert not await job_state.renew_lease(conn, job_id=job_id, token=token)
        with pytest.raises(job_state.JobStateError, match="replaced or terminated"):
            await runner._set_status(conn, job_id, "rendering", token=token)
    assert await account_state(db_pool, account[0], job_id) == ("queued", None, 10, 1)
