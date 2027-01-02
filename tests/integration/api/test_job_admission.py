import asyncio
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from app.auth import current_user
from app.rate_limit import limiter
from app.routers import jobs as jobs_router
from app.routers import series as series_router
from app.schemas import JobCreate, SeriesCreate
from app.services import jobs, series
from fastapi import FastAPI

pytestmark = pytest.mark.asyncio


def payload(account):
    return JobCreate(
        campaign_id=str(account[1]),
        source_url="https://youtu.be/source00001",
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


@pytest.mark.parametrize(
    "link",
    [
        "https://www.youtube.com/@quelquun/videos",
        "https://www.youtube.com/playlist?list=PL1234567890",
        "https://www.youtube.com/",
        "https://youtu.be/trop-court",
        "https://www.twitch.tv/videos/1234567890",
        "https://example.com/video.mp4",
        "http://127.0.0.1/watch?v=dQw4w9WgXcQ",
    ],
)
async def test_anything_but_one_video_is_refused_before_it_takes_a_turn(db_pool, account, link):
    """The worker would open every video of a channel, while everybody waits."""
    wrong = JobCreate(source_url=link, target_clip_count=1)
    async with db_pool.acquire() as conn:
        with pytest.raises(jobs.JobError) as refused:
            await jobs.create_job(conn, user_id=str(account[0]), payload=wrong)
        assert refused.value.code == "unsupported_source"
        assert await conn.fetchval("select count(*) from jobs") == 0
        assert await conn.fetchval("select count(*) from campaigns") == 1


@pytest.mark.parametrize(
    "shared",
    [
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=PL1234567890&index=4",
        "https://m.youtube.com/watch?list=PL1234567890&v=dQw4w9WgXcQ",
        "https://youtu.be/dQw4w9WgXcQ?si=who-shared-it",
        "https://youtube.com/shorts/dQw4w9WgXcQ?feature=share",
        "https://www.youtube.com/live/dQw4w9WgXcQ?si=who-shared-it",
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ",  # what we keep, and starting over sends
    ],
)
async def test_a_video_shared_from_anywhere_is_taken_alone(db_pool, account, shared):
    async with db_pool.acquire() as conn:
        job = await jobs.create_job(
            conn, user_id=str(account[0]), payload=JobCreate(source_url=shared, target_clip_count=1)
        )
    assert job.source_url == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"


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


@pytest.fixture
def side_by_side(monkeypatch):
    """Two requests sent together read the account before either is written, unless one waits
    for the other: here each leaves the second half a second to come."""
    read, inside, both = jobs.credits_svc.get_balance, [], asyncio.Event()

    async def get_balance(conn, user_id):
        inside.append(user_id)
        if len(inside) == 2:
            both.set()
        with suppress(TimeoutError):
            await asyncio.wait_for(both.wait(), 0.5)
        return await read(conn, user_id)

    monkeypatch.setattr(jobs.credits_svc, "get_balance", get_balance)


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


def create_two(pool, account):
    return create_series(pool, account, 2)


@pytest.mark.parametrize(
    "together", [(create, create), (create, create_two), (create_two, create_two)]
)
async def test_what_is_sent_together_is_counted_one_after_the_other(
    db_pool, account, quiet_queue, side_by_side, together
):
    results = await asyncio.gather(
        *(send(db_pool, account) for send in together), return_exceptions=True
    )
    [refused] = [result for result in results if isinstance(result, jobs.JobError)]
    assert refused.code == "concurrent_jobs_exceeded"
    [accepted] = [result for result in results if result is not refused]
    async with db_pool.acquire() as conn:
        assert await conn.fetchval("select count(*) from jobs") == len(
            getattr(accepted, "jobs", [accepted])
        )


@pytest.mark.parametrize("send", [create, create_two])
async def test_more_clips_than_the_plan_gives_a_video_are_refused(
    db_pool, account, quiet_queue, send
):
    async with db_pool.acquire() as conn:
        await conn.execute("update plan_definitions set max_clips_per_video = 2")
    with pytest.raises(jobs.JobError) as refused:
        await send(db_pool, account)
    assert refused.value.code == "clip_count_exceeded"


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


async def ended(pool, account, code, *hours_ago, status="failed"):
    async with pool.acquire() as conn:
        for hours in hours_ago:
            await conn.execute(
                """insert into jobs (user_id, source_url, target_clip_count, credits_estimated,
                                     status, error_code, finished_at)
                   values ($1, 'https://youtu.be/test', 3, 3, $2, $3,
                           now() - $4 * interval '1 hour')""",
                account[0], status, code, hours,
            )


async def test_five_videos_without_a_clip_ask_for_a_pause(db_pool, account, quiet_queue):
    await ended(db_pool, account, "no_speech", 30, 23, 10)
    await ended(db_pool, account, "no_clips_selected", 5)
    await ended(db_pool, account, "render_qc_failed", 2)
    async with db_pool.acquire() as conn:
        fifth = await create(db_pool, account)  # four in the last 24 hours
        await conn.execute(
            """update jobs set status = 'failed', error_code = 'no_speech', finished_at = now()
                where id = $1""",
            fifth.id,
        )
        for refuse in (create(db_pool, account), create_series(db_pool, account, 2)):
            with pytest.raises(jobs.JobError) as refused:
                await refuse
            assert refused.value.code == "too_many_empty_videos"
            # When the first of the five is a day old.
            wait = refused.value.retry_at - datetime.now(UTC)
            assert timedelta(minutes=59) < wait <= timedelta(hours=1)
        await conn.execute("update jobs set finished_at = finished_at - interval '61 minutes'")
    assert (await create(db_pool, account)).status == "queued"


@pytest.mark.parametrize(
    "code",
    ["internal_error", "provider_unavailable", "network_unavailable", "source_blocked",
     "worker_interrupted", "download_failed", "invalid_url", "insufficient_credits"],
)
async def test_other_failures_never_ask_for_a_pause(db_pool, account, quiet_queue, code):
    """Ours are not the customer's, and a link that leads nowhere costs nothing."""
    await ended(db_pool, account, code, *range(1, 9))
    await ended(db_pool, account, None, *range(1, 9), status="completed")
    assert (await create(db_pool, account)).status == "queued"


async def paid_for(pool, account):
    """Their clips had been reserved: each was analyzed before it stopped."""
    await pool.execute(
        """insert into credit_ledger (user_id, job_id, delta, reason)
           select user_id, id, d.delta, d.reason::credit_reason
             from jobs, (values (-1, 'job_debit'), (1, 'job_refund')) as d (delta, reason)
            where user_id = $1""",
        account[0],
    )


async def test_ten_videos_analyzed_for_nothing_ask_for_a_pause(db_pool, account, quiet_queue):
    await ended(db_pool, account, "internal_error", *range(1, 9))
    await ended(db_pool, account, "worker_interrupted", 23)
    await ended(db_pool, account, None, 2)  # an old row without a code
    await ended(db_pool, account, "internal_error", 25)
    assert (job := await create(db_pool, account)).status == "queued", "nothing was analyzed"
    await db_pool.execute("delete from jobs where id = $1", job.id)
    await paid_for(db_pool, account)
    with pytest.raises(jobs.JobError) as refused:
        await create(db_pool, account)
    assert refused.value.code == "too_many_empty_videos"
    wait = refused.value.retry_at - datetime.now(UTC)
    assert timedelta(minutes=59) < wait <= timedelta(hours=1)


@pytest.mark.parametrize("code", ["provider_unavailable", "network_unavailable"])
async def test_our_outages_never_ask_for_a_pause(db_pool, account, quiet_queue, code):
    await ended(db_pool, account, code, *range(1, 16))
    await paid_for(db_pool, account)
    assert (await create(db_pool, account)).status == "queued"


async def test_an_account_sends_so_many_videos_in_a_day(
    db_pool, account, quiet_queue, monkeypatch
):
    monkeypatch.setattr(jobs, "SENT_VIDEOS_PER_DAY", 3)
    await ended(db_pool, account, None, 1, 1, 1, status="canceled")
    await db_pool.execute("delete from jobs where id = (select id from jobs limit 1)")
    with pytest.raises(jobs.JobError) as together:
        await create_series(db_pool, account, 2)  # two are sent, and there is room for one
    assert together.value.code == "too_many_videos"
    await ended(db_pool, account, None, 1, status="canceled")
    await db_pool.execute("update jobs set queued_at = now() - interval '23 hours'")
    for refuse in (create(db_pool, account), create_series(db_pool, account, 2)):
        with pytest.raises(jobs.JobError) as refused:
            await refuse
        assert refused.value.code == "too_many_videos"
        wait = refused.value.retry_at - datetime.now(UTC)
        assert timedelta(minutes=59) < wait <= timedelta(hours=1)
    await db_pool.execute("update jobs set queued_at = now() - interval '25 hours'")
    assert (await create(db_pool, account)).status == "queued"


@pytest.mark.parametrize("path", ["/jobs", "/series"])
async def test_the_refusal_says_when_to_come_back(
    db_pool, account, quiet_queue, monkeypatch, path
):
    await ended(db_pool, account, "no_speech", 23, 4, 3, 2, 1)
    async with db_pool.acquire() as conn:
        await conn.execute("update subscriptions set plan_code = 'pro'")
        expected = await conn.fetchval(
            "select min(finished_at) + interval '24 hours' from jobs"
        )
    app = FastAPI()
    app.state.limiter = limiter
    monkeypatch.setattr(limiter, "enabled", False)
    for router in (jobs_router, series_router):
        monkeypatch.setattr(router, "get_pool", lambda: db_pool)
        app.include_router(router.router)
    app.dependency_overrides[current_user] = lambda: SimpleNamespace(user_id=str(account[0]))
    links = ["https://youtu.be/abcdefghijk", "https://youtu.be/bcdefghijkl"]
    source = {"/jobs": {"source_url": links[0]}, "/series": {"source_urls": links}}[path]
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://api"
    ) as client:
        answer = await client.post(path, json={"campaign_id": str(account[1]), **source})
    detail = answer.json()["detail"]
    assert (answer.status_code, detail["code"]) == (422, "too_many_empty_videos")
    assert datetime.fromisoformat(detail["retry_at"]) == expected
    assert f"{expected:%H:%M} UTC" in detail["message"]
