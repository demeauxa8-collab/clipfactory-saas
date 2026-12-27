"""The worker says whether it can work, and keeps videos queued while it cannot."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from app import disk_room, main, worker_status
from app.attempt_journal import AttemptJournal

pytestmark = pytest.mark.asyncio


class Redis:
    """The two calls the loop makes, with the keys it publishes."""

    def __init__(self):
        self.published = []

    async def blpop(self, *_args, **_kwargs):
        await asyncio.sleep(0.02)

    async def set(self, key, value, *, ex):
        self.published.append((key, json.loads(value), ex))

    async def aclose(self):
        pass

    @property
    def states(self):
        return [value["state"] for _, value, _ in self.published]


@pytest.fixture
def loop_bench(db_pool, tmp_path, monkeypatch):
    """The real loop on the real database; ``run`` stands for the pipeline."""
    redis = Redis()
    started = []
    bench = SimpleNamespace(redis=redis, started=started, outcomes=[], refused=False,
                            silences=0, asked=0, said_meanwhile=[])

    async def run(_pool, job_id, *, attempt_journal=None):
        started.append(job_id)
        outcome = bench.outcomes.pop(0) if bench.outcomes else None
        async with db_pool.acquire() as conn:
            await conn.execute(
                "update jobs set status = $2, error_code = $3 where id = $1",
                job_id, "failed" if outcome else "completed", outcome,
            )
        return outcome

    async def account():
        return worker_status.Account(refused=bench.refused, low=False)

    async def provider_answers():
        """It stays silent as many times as the test says, then answers."""
        bench.asked += 1
        before = len(redis.states)
        await asyncio.sleep(0.12)  # long enough for the health of the worker to be published
        bench.said_meanwhile += redis.states[before:]
        bench.silences -= 1
        return bench.silences < 0

    monkeypatch.setattr(main, "run_job", run)
    monkeypatch.setattr(main, "get_pool", lambda: db_pool)
    monkeypatch.setattr(main.redis_async, "from_url", lambda *_a, **_k: redis)
    monkeypatch.setattr(worker_status, "read_account", account)
    monkeypatch.setattr(worker_status, "provider_answers", provider_answers)
    monkeypatch.setattr(worker_status, "PROBE_EVERY_SECONDS", 0.05)
    monkeypatch.setattr(worker_status, "BEAT_SECONDS", 0.05)
    monkeypatch.setattr(worker_status, "REFUSED_CHECK_SECONDS", 0.05)
    monkeypatch.setattr(main, "PAUSED_TURN_SECONDS", 0.02)

    async def turn(until=None, *, seconds=0.0):
        """Run the loop until something happens, then ``seconds`` more."""
        stop = asyncio.Event()
        with AttemptJournal(str(tmp_path / "state"), str(tmp_path / "work")) as journal:
            loop = asyncio.create_task(main._worker_loop(stop, journal))
            async with asyncio.timeout(10):
                while until is not None and not until():
                    await asyncio.sleep(0.01)
            await asyncio.sleep(seconds)
            stop.set()
            await asyncio.wait_for(loop, 10)

    bench.turn = turn
    return bench


async def queue_video(pool, account):
    async with pool.acquire() as conn:
        return str(
            await conn.fetchval(
                """insert into jobs (user_id, campaign_id, source_url, target_clip_count,
                   credits_estimated) values ($1, $2, 'https://youtu.be/test', 3, 1) returning id""",
                *account,
            )
        )


async def test_an_idle_worker_publishes_that_it_is_ready(loop_bench):
    await loop_bench.turn(lambda: len(loop_bench.redis.published) > 2)
    key, value, ttl = loop_bench.redis.published[0]
    assert key == "clipfactory:worker:status"
    assert value == {"state": "ready", "credit": "ok"}
    assert ttl == worker_status.STATUS_TTL_SECONDS


async def test_videos_wait_while_our_account_is_refused_then_leave_alone(
    db_pool, account, loop_bench
):
    video = await queue_video(db_pool, account)
    loop_bench.refused = True
    await loop_bench.turn(lambda: loop_bench.redis.states, seconds=0.3)
    assert loop_bench.started == []
    assert set(loop_bench.redis.states) == {"paused"}
    async with db_pool.acquire() as conn:
        assert await conn.fetchval("select status::text from jobs where id = $1", video) == "queued"

    loop_bench.refused = False
    await loop_bench.turn(lambda: loop_bench.started)
    assert loop_bench.started == [video]
    assert loop_bench.redis.states[-1] == "ready"


async def test_videos_wait_while_the_disk_is_nearly_full_then_leave_alone(
    db_pool, account, loop_bench, tmp_path, monkeypatch
):
    disk = SimpleNamespace(free=9e9)
    monkeypatch.setattr(disk_room.shutil, "disk_usage", lambda _path: disk)
    monkeypatch.setattr(disk_room, "get_settings", lambda: SimpleNamespace(
        worker_tmp_dir=str(tmp_path / "work"), kept_sources_dir="", min_free_disk_gb=10,
        worker_concurrency=1,
        disk_cleaning_enabled=True))
    video = await queue_video(db_pool, account)
    await loop_bench.turn(lambda: loop_bench.redis.states, seconds=0.3)
    assert loop_bench.started == []
    assert set(loop_bench.redis.states) == {"paused"}

    def started_once_there_is_room():
        if loop_bench.redis.states[-1:] == ["paused"]:
            disk.free = 11e9
        return loop_bench.started

    await loop_bench.turn(started_once_there_is_room)
    assert loop_bench.started == [video]
    assert loop_bench.redis.states[-1] == "ready"


async def test_what_a_finished_video_left_makes_room_for_the_next_one(
    db_pool, account, loop_bench, tmp_path, monkeypatch
):
    over, video = [await queue_video(db_pool, account) for _ in range(2)]
    await db_pool.execute("update jobs set status = 'completed' where id = $1", over)
    left = tmp_path / "work" / over / str(uuid4())
    left.mkdir(parents=True)
    monkeypatch.setattr(disk_room.shutil, "disk_usage", lambda _path: SimpleNamespace(
        free=5e9 if left.exists() else 25e9))
    monkeypatch.setattr(disk_room, "get_settings", lambda: SimpleNamespace(
        worker_tmp_dir=str(tmp_path / "work"), kept_sources_dir="", min_free_disk_gb=10,
        worker_concurrency=1,
        disk_cleaning_enabled=True))
    await loop_bench.turn(lambda: loop_bench.started)
    assert loop_bench.started == [video] and not left.exists()
    assert "paused" not in loop_bench.redis.states


async def test_one_outage_does_not_fail_the_whole_queue(
    db_pool, account, loop_bench, monkeypatch
):
    monkeypatch.setattr(worker_status, "PAUSES_AFTER_OUTAGE_SECONDS", (1.0, 60.0))
    first, second = [await queue_video(db_pool, account) for _ in range(2)]
    loop_bench.outcomes = ["provider_unavailable"]
    paused_with = []

    def second_left():
        if loop_bench.redis.states[-1:] == ["paused"]:
            paused_with.append(list(loop_bench.started))
        return len(loop_bench.started) == 2

    await loop_bench.turn(second_left)
    assert paused_with and all(started == [first] for started in paused_with)
    assert loop_bench.started == [first, second]


@pytest.mark.parametrize("outage", ["provider_unavailable", "network_unavailable"])
async def test_no_video_leaves_before_the_provider_answers(
    db_pool, account, loop_bench, monkeypatch, outage
):
    monkeypatch.setattr(worker_status, "PAUSES_AFTER_OUTAGE_SECONDS", (0.05,))
    videos = [await queue_video(db_pool, account) for _ in range(3)]
    loop_bench.outcomes, loop_bench.silences = [outage], 3
    asked_when_leaving = []

    def all_left():
        asked_when_leaving.extend(
            [loop_bench.asked] * (len(loop_bench.started) - len(asked_when_leaving)))
        return len(loop_bench.started) == 3

    await loop_bench.turn(all_left)
    # Three silences and an answer before the second video; nothing more for the third.
    assert loop_bench.started == videos and asked_when_leaving == [0, 4, 4]
    # The health check must not look fine while nobody has answered yet.
    assert set(loop_bench.said_meanwhile) == {"paused"}


async def test_a_provider_that_stays_away_is_asked_once_a_minute(
    db_pool, account, loop_bench, monkeypatch
):
    monkeypatch.setattr(worker_status, "PAUSES_AFTER_OUTAGE_SECONDS", (0.05,))
    monkeypatch.setattr(worker_status, "PROBE_EVERY_SECONDS", 60.0)
    first, _ = [await queue_video(db_pool, account) for _ in range(2)]
    loop_bench.outcomes, loop_bench.silences = ["provider_unavailable"], 1000
    await loop_bench.turn(lambda: loop_bench.asked, seconds=0.5)
    assert (loop_bench.started, loop_bench.asked) == ([first], 1)
    assert loop_bench.redis.states[-1] == "paused"


async def test_an_empty_queue_asks_nothing_and_is_not_paused(
    db_pool, account, loop_bench, monkeypatch
):
    """Nobody waits for the provider: no question to pay, and no alarm for us."""
    monkeypatch.setattr(worker_status, "PAUSES_AFTER_OUTAGE_SECONDS", (0.05,))
    first = await queue_video(db_pool, account)
    loop_bench.outcomes, loop_bench.silences = ["provider_unavailable"], 1
    sent = []

    def another_one_left():
        states = loop_bench.redis.states
        if not sent and "paused" in states and states[-1] == "ready":
            assert loop_bench.asked == 0
            sent.append(asyncio.ensure_future(queue_video(db_pool, account)))
        return len(loop_bench.started) == 2

    await loop_bench.turn(another_one_left)
    assert loop_bench.started == [first, await sent[0]]
    assert loop_bench.asked == 2  # the next video is the one that asks: a silence, then an answer


async def test_a_video_sent_right_after_the_look_at_the_queue_waits_for_the_answer_too(
    db_pool, account, loop_bench, monkeypatch
):
    monkeypatch.setattr(worker_status, "PAUSES_AFTER_OUTAGE_SECONDS", (0.05,))
    first = await queue_video(db_pool, account)
    loop_bench.outcomes = ["provider_unavailable"]
    look, sent = worker_status.WorkerStatus._ask_the_provider, []

    async def then_somebody_arrives(status):
        await look(status)
        if not sent:
            sent.append(await queue_video(db_pool, account))

    monkeypatch.setattr(worker_status.WorkerStatus, "_ask_the_provider", then_somebody_arrives)
    await loop_bench.turn(lambda: len(loop_bench.started) == 2)
    assert loop_bench.started == [first, *sent] and loop_bench.asked == 1


async def test_only_an_outage_of_the_provider_is_asked_about(
    db_pool, account, loop_bench, monkeypatch
):
    monkeypatch.setattr(worker_status, "PAUSES_AFTER_OUTAGE_SECONDS", (0.05,))
    videos = [await queue_video(db_pool, account) for _ in range(3)]
    loop_bench.outcomes = ["source_blocked", "no_clips_selected"]
    await loop_bench.turn(lambda: len(loop_bench.started) == 3)
    assert loop_bench.started == videos and loop_bench.asked == 0


async def test_a_refused_account_is_read_not_asked(db_pool, account, loop_bench, monkeypatch):
    monkeypatch.setattr(worker_status, "PAUSES_AFTER_OUTAGE_SECONDS", (0.05,))
    first, second = [await queue_video(db_pool, account) for _ in range(2)]
    loop_bench.outcomes = ["provider_unavailable"]
    turns = []

    async def account_of_ours():
        """Refused by the time the first video ends, until somebody pays the bill."""
        return worker_status.Account(refused=bool(loop_bench.started) and len(turns) < 40)

    def second_left():
        if loop_bench.started == [first]:
            turns.append(loop_bench.asked)
        return len(loop_bench.started) == 2

    monkeypatch.setattr(worker_status, "read_account", account_of_ours)
    await loop_bench.turn(second_left)
    assert loop_bench.started == [first, second]
    assert turns[:40] == [0] * 40 and loop_bench.asked == 1


async def test_an_ordinary_failure_does_not_slow_the_queue(db_pool, account, loop_bench):
    videos = [await queue_video(db_pool, account) for _ in range(2)]
    loop_bench.outcomes = ["no_clips_selected"]
    await loop_bench.turn(lambda: len(loop_bench.started) == 2)
    assert loop_bench.started == videos
    assert set(loop_bench.redis.states) <= {"ready"}


async def test_a_stuck_loop_goes_silent(loop_bench, monkeypatch):
    """The process is alive but claims nothing: it must not look healthy."""
    monkeypatch.setattr(worker_status, "STUCK_AFTER_SECONDS", 0.1)
    monkeypatch.setattr(
        main, "end_abandoned_attempts", AsyncMock(side_effect=ConnectionError("database"))
    )
    await loop_bench.turn(seconds=0.5)
    assert loop_bench.redis.published == []


async def test_redis_out_of_reach_never_stops_the_loop(db_pool, account, loop_bench):
    async def refuse(*_args, **_kwargs):
        raise ConnectionError("redis")

    loop_bench.redis.set = refuse
    video = await queue_video(db_pool, account)
    await loop_bench.turn(lambda: loop_bench.started)
    assert loop_bench.started == [video]


async def test_whether_all_that_could_not_be_fetched_comes_from_one_account(db_pool, account):
    mine, other = account[0], uuid4()
    await db_pool.execute("insert into auth.users (id, email) values ($1, 'other@example.com')", other)

    async def one_account_after(user, status, minutes_ago=None, *, tries=0, code=None):
        await db_pool.execute(
            """insert into jobs (user_id, source_url, target_clip_count, credits_estimated, status,
                   retry_count, error_code, finished_at)
               values ($1, 'https://youtu.be/test', 1, 1, $2::job_status, $3, $4,
                   now() - make_interval(mins => $5))""",
            user, status, tries, code, minutes_ago,
        )
        return await db_pool.fetchval(worker_status.ONE_ACCOUNT_SQL)

    assert not await db_pool.fetchval(worker_status.ONE_ACCOUNT_SQL)
    # The first video of all: nothing was ever delivered.
    assert await one_account_after(mine, "queued", tries=1)
    assert await one_account_after(mine, "failed", 1, code="source_blocked")
    assert await one_account_after(other, "queued")  # it only waits its turn
    assert await one_account_after(other, "failed", 3, code="no_clips_selected")
    assert await one_account_after(other, "failed", 61, code="source_blocked")
    assert not await one_account_after(other, "failed", 3, code="source_blocked")
    assert await one_account_after(other, "completed", 2)  # we could fetch, since
