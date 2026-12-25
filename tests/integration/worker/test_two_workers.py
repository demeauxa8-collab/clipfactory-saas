"""Two whole loops on the same queue, in a real database: never the same video twice."""

import asyncio
import json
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
        self.keys[key] = value

    async def get(self, key):
        return self.keys.get(key)

    async def blpop(self, *_args, **_kwargs):
        await asyncio.sleep(0.02)

    async def aclose(self):
        pass


async def somebody_with_a_video(pool, n: int) -> str:
    """Accounts hold one video at a time: two at once are always of two people."""
    user = uuid4()
    async with pool.acquire() as conn:
        await conn.execute(
            "insert into auth.users (id, email) values ($1, $2)", user, f"person{n}@example.com")
        campaign = await conn.fetchval(
            "insert into campaigns (user_id, name) values ($1, 'Test') returning id", user)
        return str(await conn.fetchval(
            """insert into jobs (user_id, campaign_id, source_url, target_clip_count,
                                 credits_estimated)
               values ($1, $2, 'https://youtu.be/test', 1, 1) returning id""", user, campaign))


@pytest.mark.parametrize("workers", [2, 3])
async def test_every_video_is_made_once_and_as_many_at_a_time_as_there_are_workers(
    db_pool, tmp_path, monkeypatch, workers
):
    videos = [await somebody_with_a_video(db_pool, n) for n in range(12)]
    making, made, most, lost = set(), [], [], []

    async def make(pool, job_id, *, attempt_journal):
        """What run_job does with the queue, and a video that takes a moment."""
        token = str(uuid4())
        attempt_journal.start(job_id, token)
        async with pool.acquire() as conn:
            if await claim_job(conn, job_id, token=token) is None:
                lost.append(job_id)
                return "not_queued"
        making.add(job_id)
        most.append(len(making))
        await asyncio.sleep(0.05)
        async with pool.acquire() as conn:
            await conn.execute("update jobs set status = 'completed' where id = $1", job_id)
        making.remove(job_id)
        made.append(job_id)
        return None

    redis = Redis()
    monkeypatch.setattr(main, "run_job", make)
    monkeypatch.setattr(main, "get_pool", lambda: db_pool)
    monkeypatch.setattr(main.redis_async, "from_url", lambda *_a, **_k: redis)
    monkeypatch.setattr(worker_status, "read_account", AsyncMock(return_value=None))
    monkeypatch.setattr(worker_status.DiskRoom, "is_low", AsyncMock(return_value=False))
    stop = asyncio.Event()

    async def worker(slot):
        with AttemptJournal(str(tmp_path / str(slot)), str(tmp_path / "work")) as journal:
            await main._worker_loop(stop, journal, slot=slot)

    loops = [asyncio.create_task(worker(slot)) for slot in range(1, workers + 1)]
    async with asyncio.timeout(20):
        while len(made) < len(videos):
            await asyncio.sleep(0.01)
    stop.set()
    await asyncio.wait_for(asyncio.gather(*loops), 10)
    assert sorted(made) == sorted(videos)
    assert max(most) == workers
    assert lost, "they never met on the same video: this test proves nothing"
    assert json.loads(redis.keys[worker_status.STATUS_KEY])["state"] == "ready"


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
