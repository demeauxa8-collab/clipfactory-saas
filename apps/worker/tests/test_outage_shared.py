"""An outage belongs to the queue: the workers beside the one that met it wait with it."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app import worker_status
from app.worker_status import ONE_ACCOUNT_SQL, OUTAGE_KEY, STATUS_KEY, WorkerStatus


class Clock:
    """The time of the workers and of Redis, moved by hand."""

    def __init__(self):
        self.now = 1000.0

    def monotonic(self):
        return self.now


class Redis:
    def __init__(self, clock):
        self.clock, self.keys, self.writes, self.reads = clock, {}, [], 0

    async def set(self, key, value, *, ex):
        assert isinstance(ex, int) and ex > 0
        self.keys[key] = (value, self.clock.now + ex)
        self.writes.append((key, json.loads(value)))

    async def get(self, key):
        self.reads += 1
        value, until = self.keys.get(key, (None, 0.0))
        return value if self.clock.now < until else None

    def said(self):
        return [value["state"] for key, value in self.writes if key == STATUS_KEY]


@pytest.fixture
def bench(monkeypatch):
    clock = Clock()
    redis = Redis(clock)
    # A video waits, and those that could not be fetched come from more than one account.
    told = {ONE_ACCOUNT_SQL: False}
    pool = SimpleNamespace(fetchval=AsyncMock(side_effect=lambda sql: told.get(sql, True)))
    asked = AsyncMock(return_value=False)
    monkeypatch.setattr(worker_status, "time", clock)
    monkeypatch.setattr(worker_status, "read_account", AsyncMock(return_value=None))
    monkeypatch.setattr(worker_status.DiskRoom, "is_low", AsyncMock(return_value=False))
    monkeypatch.setattr(worker_status, "provider_answers", asked)
    return SimpleNamespace(
        clock=clock, redis=redis, asked=asked, pool=pool, told=told,
        worker=lambda slot: WorkerStatus(redis, pool, slot=slot))


async def test_the_others_wait_with_the_one_that_met_the_outage(bench):
    one, two = bench.worker(1), bench.worker(2)
    assert await one.turn() and await two.turn()
    await two.finished("source_blocked")
    for _ in range(59):
        bench.clock.now += 1
        assert not await one.turn() and not await two.turn()
    # Its page and its health check must not hesitate between two answers.
    assert bench.redis.said()[-1] == "paused"


async def test_a_worker_in_the_middle_of_its_video_does_not_say_that_all_is_well(
    bench, monkeypatch
):
    monkeypatch.setattr(worker_status, "BEAT_SECONDS", 0.01)
    one, two = bench.worker(1), bench.worker(2)
    assert await one.turn()
    await one.start()
    try:
        with one.working():
            await asyncio.sleep(0.05)
            await two.finished("source_blocked")
            await asyncio.sleep(0.05)
            told = len(bench.redis.writes)
            await asyncio.sleep(0.1)
    finally:
        await one.stop()
    assert "ready" in bench.redis.said()[:-1]
    assert bench.redis.said()[-1] == "paused" and len(bench.redis.writes) == told


async def test_one_video_tries_the_way_then_the_others_leave(bench):
    one, two = bench.worker(1), bench.worker(2)
    await one.finished("source_blocked")
    assert not await one.turn() and not await two.turn()
    bench.clock.now += 61
    assert await one.turn()  # it goes, and its video takes time
    left = []
    for second in range(120):
        bench.clock.now += 1
        if await two.turn():
            left.append(second)
    assert left and 20 <= left[0] <= 91, "time for a download to pass or to be refused"
    assert len(left) == 120 - left[0], "once gone, it does not stop again"


async def test_the_pauses_get_longer_whoever_tries(bench):
    one, two = bench.worker(1), bench.worker(2)
    await one.finished("source_blocked")
    assert not await one.turn() and not await two.turn()
    bench.clock.now += 200
    assert await two.turn()
    began = bench.clock.now
    await two.finished("source_blocked")
    while not await two.turn():
        bench.clock.now += 1
    assert bench.clock.now - began == 180


async def test_two_videos_that_meet_the_same_outage_never_wait_for_each_other(bench):
    one, two = bench.worker(1), bench.worker(2)
    await one.finished("source_blocked")
    bench.clock.now += 5
    await two.finished("source_blocked")
    gone = {}
    for _ in range(600):
        bench.clock.now += 1
        for name, worker in (("one", one), ("two", two)):
            if await worker.turn():
                gone.setdefault(name, bench.clock.now - 1005)
    assert set(gone) == {"one", "two"}
    assert min(gone.values()) <= 185 and max(gone.values()) <= 280


async def test_only_one_of_them_asks_the_provider(bench):
    one, two = bench.worker(1), bench.worker(2)
    await one.finished("provider_unavailable")
    await two.finished("provider_unavailable")
    for _ in range(600):
        bench.clock.now += 1
        await one.turn()
        await two.turn()
    assert 5 <= bench.asked.await_count <= 10  # once a minute, as a worker alone


async def test_the_others_do_not_wait_for_a_worker_that_died(bench):
    one, two = bench.worker(1), bench.worker(2)
    await one.finished("provider_unavailable")
    assert not await one.turn() and not await two.turn()
    bench.clock.now += worker_status.STATUS_TTL_SECONDS + 1  # nothing from it any more
    assert await two.turn()


async def test_without_redis_each_one_relies_on_what_it_met(bench):
    one, two = bench.worker(1), bench.worker(2)
    bench.redis.set = bench.redis.get = AsyncMock(side_effect=ConnectionError("redis"))
    await one.finished("source_blocked")
    assert not await one.turn()
    assert await two.turn()


async def test_a_worker_alone_reads_nothing_and_says_nothing_more(bench):
    alone = bench.worker(0)
    await alone.finished("source_blocked")
    assert not await alone.turn()
    bench.clock.now += 61
    assert await alone.turn()
    assert bench.redis.reads == 0
    assert {key for key, _ in bench.redis.writes} == {STATUS_KEY} != {OUTAGE_KEY}


async def test_a_video_another_worker_took_says_nothing_about_the_outage(bench):
    """Both saw it in the queue, the other was faster: the way was not tried."""
    alone = bench.worker(0)
    await alone.finished("source_blocked")
    bench.clock.now += 61
    assert await alone.turn()
    await alone.finished("not_queued")
    began = bench.clock.now
    await alone.finished("source_blocked")
    while not await alone.turn():
        bench.clock.now += 1
    assert bench.clock.now - began == 180


async def _pause_after(bench, worker, code):
    began = bench.clock.now
    await worker.finished(code)
    while not await worker.turn():
        bench.clock.now += 1
    return bench.clock.now - began


async def test_the_links_of_one_account_never_hold_the_others_more_than_a_minute(bench):
    """Three tries of a link nobody can fetch, then the same person sends another one like it."""
    alone, bench.told[ONE_ACCOUNT_SQL] = bench.worker(0), True
    assert [await _pause_after(bench, alone, "source_blocked") for _ in range(6)] == [60] * 6


async def test_when_the_links_of_two_accounts_fail_it_is_us(bench):
    alone, bench.told[ONE_ACCOUNT_SQL] = bench.worker(0), True
    assert await _pause_after(bench, alone, "source_blocked") == 60
    bench.told[ONE_ACCOUNT_SQL] = False
    assert [await _pause_after(bench, alone, "source_blocked") for _ in range(4)] == [
        60, 180, 600, 600]


async def test_one_account_or_not_a_provider_that_went_away_is_an_outage(bench):
    alone, bench.told[ONE_ACCOUNT_SQL] = bench.worker(0), True
    bench.asked.return_value = True
    assert [await _pause_after(bench, alone, "provider_unavailable") for _ in range(3)] == [
        60, 180, 600]


async def test_when_nobody_can_say_whose_links_they_are_the_pauses_get_longer(bench):
    alone = bench.worker(0)
    bench.pool.fetchval = AsyncMock(side_effect=ConnectionError("database"))
    assert [await _pause_after(bench, alone, "source_blocked") for _ in range(3)] == [
        60, 180, 600]
