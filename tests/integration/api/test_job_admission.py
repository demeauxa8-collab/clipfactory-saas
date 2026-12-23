import asyncio
from unittest.mock import AsyncMock

import pytest
from app.schemas import JobCreate, SeriesCreate
from app.services import jobs, series

pytestmark = pytest.mark.asyncio


def payload(account):
    return JobCreate(
        campaign_id=str(account[1]),
        source_url="https://youtu.be/test",
        target_clip_count=3,
    )


async def create(pool, account):
    async with pool.acquire() as conn:
        return await jobs.create_job(
            conn, user_id=str(account[0]), payload=payload(account)
        )


async def test_simultaneous_admissions_respect_concurrency_limit(
    db_pool, account, monkeypatch
):
    enqueue = AsyncMock()
    monkeypatch.setattr(jobs.queue_svc, "enqueue_job", enqueue)
    results = await asyncio.gather(
        *(create(db_pool, account) for _ in range(3)), return_exceptions=True
    )
    assert sum(isinstance(result, jobs.JobError) for result in results) == 2
    assert all(
        result.code == "concurrent_jobs_exceeded"
        for result in results
        if isinstance(result, jobs.JobError)
    )
    enqueue.assert_awaited_once()


async def test_a_video_is_accepted_while_redis_is_down(db_pool, account, monkeypatch):
    """The worker reads the queue in Postgres; Redis only wakes it up sooner."""
    monkeypatch.setattr(
        jobs.queue_svc, "enqueue_job", AsyncMock(side_effect=OSError("offline"))
    )
    job = await create(db_pool, account)
    assert (job.status, job.error_code) == ("queued", None)
    async with db_pool.acquire() as conn:
        assert await conn.fetchval("select status::text from jobs") == "queued"
        assert await conn.fetchval("select sum(delta) from credit_ledger") == 10


async def test_a_silent_redis_does_not_hold_the_customer(db_pool, account, monkeypatch):
    async def never(job_id):
        await asyncio.sleep(60)

    monkeypatch.setattr(jobs.queue_svc, "enqueue_job", never)
    monkeypatch.setattr(jobs, "ENQUEUE_TIMEOUT_SECONDS", 0.05, raising=False)
    job = await asyncio.wait_for(create(db_pool, account), 5)
    assert job.status == "queued"


async def test_lost_queue_response_does_not_fail_already_claimed_job(
    db_pool, account, monkeypatch
):
    async def enqueue_then_timeout(job_id):
        async with db_pool.acquire() as conn:
            await conn.execute(
                "update jobs set status = 'downloading' where id = $1", job_id
            )
        raise TimeoutError("response lost after push")

    monkeypatch.setattr(jobs.queue_svc, "enqueue_job", enqueue_then_timeout)
    job = await create(db_pool, account)
    assert job.status == "downloading"


async def leave(pool, account, clips):
    """The account has this many clips left (the shared fixture gives it ten)."""
    async with pool.acquire() as conn:
        await conn.execute(
            """insert into credit_ledger (user_id, delta, reason)
               values ($1, $2, 'manual_adjustment')""",
            account[0], clips - 10,
        )


@pytest.fixture
def quiet_queue(monkeypatch):
    monkeypatch.setattr(jobs.queue_svc, "enqueue_job", AsyncMock())


@pytest.mark.parametrize(("left", "announced"), [(10, 3), (3, 3), (2, 2), (1, 1)])
async def test_a_video_announces_the_clips_it_can_expect(
    db_pool, account, quiet_queue, left, announced
):
    await leave(db_pool, account, left)
    job = await create(db_pool, account)
    assert (job.target_clip_count, job.credits_estimated) == (3, announced)
    async with db_pool.acquire() as conn:  # announced, not taken
        assert await conn.fetchval("select sum(delta) from credit_ledger") == left


async def test_a_video_is_refused_without_a_clip_left(db_pool, account, quiet_queue):
    await leave(db_pool, account, 0)
    with pytest.raises(jobs.JobError) as refused:
        await create(db_pool, account)
    assert refused.value.code == "insufficient_credits"


async def create_series(pool, account, sources):
    payload = SeriesCreate(
        campaign_id=str(account[1]),
        source_urls=[f"https://youtu.be/source{i:05}" for i in range(sources)],
    )
    async with pool.acquire() as conn:
        # Series belong to Pro, which this account does not have.
        await conn.execute("update subscriptions set plan_code = 'pro'")
        return await series.create_series(conn, user_id=str(account[0]), payload=payload)


@pytest.mark.parametrize(
    ("left", "sources", "announced"),
    [
        (10, 3, [3, 3, 3]),
        # One clip stays for every source that waits.
        (4, 3, [2, 1, 1]),
        (7, 3, [3, 3, 1]),
        (3, 3, [1, 1, 1]),
        (2, 3, None),
    ],
)
async def test_a_series_shares_the_clips_left(
    db_pool, account, quiet_queue, left, sources, announced
):
    await leave(db_pool, account, left)
    if announced is None:
        with pytest.raises(jobs.JobError) as refused:
            await create_series(db_pool, account, sources)
        assert refused.value.code == "insufficient_credits"
        return
    created = await create_series(db_pool, account, sources)
    assert [job.credits_estimated for job in created.jobs] == announced
