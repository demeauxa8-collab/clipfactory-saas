"""Two whole loops on the same queue, in a real database: never the same video twice."""

import asyncio
import json
import time
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from app import main, worker_status
from app.attempt_journal import AttemptJournal
from app.pipeline import runner
from app.pipeline.job_state import claim_job

pytestmark = pytest.mark.asyncio


class Redis:
    def __init__(self):
        self.keys = {}

    async def set(self, key, value, *, ex):
        self.keys[key] = (value, time.monotonic() + ex)

    async def get(self, key):
        value, until = self.keys.get(key, (None, 0.0))
        return value if time.monotonic() < until else None

    async def blpop(self, *_args, **_kwargs):
        await asyncio.sleep(0.02)

    async def aclose(self):
        pass


async def somebody_with_a_video(pool, n: int, *, paying=False, waited=0) -> str:
    """Accounts hold one video at a time: two at once are always of two people."""
    user = uuid4()
    async with pool.acquire() as conn:
        await conn.execute(
            "insert into auth.users (id, email) values ($1, $2)", user, f"person{n}@example.com")
        if paying:
            await conn.execute(
                """insert into subscriptions (user_id, plan_code, status)
                   values ($1, 'starter', 'active')""", user)
        campaign = await conn.fetchval(
            "insert into campaigns (user_id, name) values ($1, 'Test') returning id", user)
        return str(await conn.fetchval(
            """insert into jobs (user_id, campaign_id, source_url, target_clip_count,
                                 credits_estimated, queued_at)
               values ($1, $2, 'https://youtu.be/test', 1, 1, now() - $3 * interval '1 minute')
               returning id""", user, campaign, waited))


async def take(pool, job_id: str, journal) -> bool:
    """What run_job does with the queue before any work."""
    token = str(uuid4())
    journal.start(job_id, token)
    async with pool.acquire() as conn:
        return await claim_job(conn, job_id, token=token) is not None


async def end(pool, job_id: str, status: str) -> None:
    async with pool.acquire() as conn:
        await conn.execute("update jobs set status = $2 where id = $1", job_id, status)


@pytest.fixture
def loops(db_pool, tmp_path, monkeypatch):
    """Whole loops side by side, on one Redis; ``make`` stands for the pipeline."""
    redis = Redis()
    monkeypatch.setattr(main, "get_pool", lambda: db_pool)
    monkeypatch.setattr(main.redis_async, "from_url", lambda *_a, **_k: redis)
    monkeypatch.setattr(worker_status, "read_account", AsyncMock(return_value=None))
    monkeypatch.setattr(worker_status.DiskRoom, "is_low", AsyncMock(return_value=False))

    @asynccontextmanager
    async def running(workers, make):
        monkeypatch.setattr(main, "run_job", make)
        stop = asyncio.Event()

        async def worker(slot):
            with AttemptJournal(str(tmp_path / str(slot)), str(tmp_path / "work")) as journal:
                await main._worker_loop(stop, journal, slot=slot)

        turning = [asyncio.create_task(worker(slot)) for slot in range(1, workers + 1)]
        try:
            async with asyncio.timeout(20):
                yield redis
        finally:
            stop.set()
            await asyncio.wait_for(asyncio.gather(*turning), 10)

    return running


@pytest.mark.parametrize("workers", [2, 3])
async def test_every_video_is_made_once_and_as_many_at_a_time_as_there_are_workers(
    db_pool, loops, workers
):
    videos = [await somebody_with_a_video(db_pool, n) for n in range(12)]
    making, made, most, lost = set(), [], [], []
    first, all_chose = iter(range(workers)), asyncio.Barrier(workers)
    early, all_busy = iter(range(workers)), asyncio.Barrier(workers)

    async def make(pool, job_id, *, attempt_journal):
        if next(first, None) is not None:
            await all_chose.wait()  # nobody took it yet: they all come for the same video
        if not await take(pool, job_id, attempt_journal):
            lost.append(job_id)
            return "not_queued"
        making.add(job_id)
        most.append(len(making))
        if next(early, None) is not None:
            await all_busy.wait()  # none ends its first video before each has one
        await end(pool, job_id, "completed")
        making.remove(job_id)
        made.append(job_id)
        return None

    async with loops(workers, make) as redis:
        while len(made) < len(videos):
            await asyncio.sleep(0.01)
    assert sorted(made) == sorted(videos)
    assert max(most) == workers
    assert len(lost) >= workers - 1, "they never met on the same video: this test proves nothing"
    assert json.loads(await redis.get(worker_status.STATUS_KEY))["state"] == "ready"


async def test_two_workers_have_one_old_trial_an_hour_between_them(db_pool, loops):
    """They choose at the same instant: the second goes to a customer, not to a trial of its own."""
    trials = [await somebody_with_a_video(db_pool, n, waited=180 - n) for n in range(3)]
    customers = [await somebody_with_a_video(db_pool, n, paying=True) for n in range(3, 7)]
    started, first, both_chose = [], iter(range(2)), asyncio.Barrier(2)

    async def make(pool, job_id, *, attempt_journal):
        if next(first, None) is not None:
            await both_chose.wait()
        if not await take(pool, job_id, attempt_journal):
            return "not_queued"
        started.append(job_id)
        await asyncio.sleep(0.05)
        await end(pool, job_id, "completed")
        return None

    async with loops(2, make):
        while len(started) < 7:
            await asyncio.sleep(0.01)
    assert started[0] == trials[0]
    assert sorted(started[1:5]) == sorted(customers)
    # No customer is waiting any more: the other trials follow, with no hour between them.
    assert sorted(started[5:]) == sorted(trials[1:])


async def test_the_outage_one_met_holds_the_others(db_pool, loops, monkeypatch):
    monkeypatch.setattr(worker_status, "PAUSES_AFTER_OUTAGE_SECONDS", (0.8,))
    monkeypatch.setattr(worker_status, "STATUS_TTL_SECONDS", 1)
    monkeypatch.setattr(main, "PAUSED_TURN_SECONDS", 0.02)
    started, told = [], ["ready"]

    async def make(pool, job_id, *, attempt_journal):
        if not await take(pool, job_id, attempt_journal):
            return "not_queued"
        started.append(time.monotonic())
        blocked = len(started) == 1  # the platform turns this machine away
        await end(pool, job_id, "failed" if blocked else "completed")
        return "source_blocked" if blocked else None

    await somebody_with_a_video(db_pool, 0)
    async with loops(2, make) as redis:

        async def listen(until):
            while not until():
                said = await redis.get(worker_status.STATUS_KEY)
                if said and json.loads(said)["state"] != told[-1]:
                    told.append(json.loads(said)["state"])
                await asyncio.sleep(0.01)

        await listen(lambda: told[-1] == "paused")
        for n in range(1, 4):
            await somebody_with_a_video(db_pool, n)
        await listen(lambda: len(started) == 4 and told[-1] == "ready")
    assert started[1] - started[0] >= 0.8
    assert told == ["ready", "paused", "ready"], "two workers must not contradict each other"


async def test_a_video_another_worker_makes_is_left_to_it(db_pool, account, tmp_path):
    async with db_pool.acquire() as conn:
        video = await conn.fetchval(
            """insert into jobs (user_id, campaign_id, source_url, target_clip_count,
                                 credits_estimated)
               values ($1, $2, 'https://youtu.be/test', 1, 1) returning id""", *account)
        assert await claim_job(conn, str(video), token="the other one")
        before = await conn.fetchrow("select * from jobs where id = $1", video)
    journal = SimpleNamespace(start=lambda *_: None)
    assert await runner.run_job(db_pool, str(video), attempt_journal=journal) == "not_queued"
    async with db_pool.acquire() as conn:
        assert await conn.fetchrow("select * from jobs where id = $1", video) == before
