"""/health turns red when customers' videos are not being processed."""

import json

import pytest
from app.routers import health
from app.services import service_state
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

pytestmark = pytest.mark.asyncio


class Redis:
    def __init__(self, status):
        self.status = status

    async def get(self, key):
        assert key == "clipfactory:worker:status"
        if isinstance(self.status, Exception):
            raise self.status
        return self.status if self.status is None else json.dumps(self.status)


READY = {"state": "ready", "credit": "ok"}


async def ask() -> dict:
    """By the door the uptime check uses: the answer must also be one the route may give."""
    app = FastAPI()
    app.include_router(health.router)
    async with AsyncClient(transport=ASGITransport(app), base_url="http://test") as http:
        answer = await http.get("/health")
    assert answer.status_code == 200, answer.text
    return answer.json()


@pytest.fixture
def service(db_pool, monkeypatch):
    redis = Redis(READY)
    monkeypatch.setattr(service_state, "get_pool", lambda: db_pool)
    monkeypatch.setattr(service_state, "get_redis", lambda: redis)
    monkeypatch.setattr(service_state, "CACHE_SECONDS", 0)
    return redis


async def video(pool, account, status, error_code=None, *, ended="1 minute", queued="2 minutes",
                started=None):
    over = status in ("completed", "failed", "canceled")
    async with pool.acquire() as conn:
        await conn.execute(
            """insert into jobs (user_id, campaign_id, source_url, target_clip_count,
                                 credits_estimated, status, error_code, queued_at, finished_at,
                                 started_at)
               values ($1, $2, 'https://youtu.be/test', 3, 1, $3::job_status, $4,
                       now() - $5::text::interval, now() - $6::text::interval,
                       now() - $7::text::interval)""",
            *account, status, error_code, queued, ended if over else None, started,
        )


async def test_healthy_service_keeps_the_answer_the_uptime_check_expects(service, db_pool, account):
    await video(db_pool, account, "completed")
    answer = await ask()
    assert answer == {
        "status": "ok", "worker": "ready", "videos": "ok", "credit": "ok", "minutes": None,
    }


async def made(pool, account, minutes, *, ago="1 hour", charged=3) -> None:
    async with pool.acquire() as conn:
        await conn.execute(
            """insert into jobs (user_id, campaign_id, source_url, target_clip_count,
                                 credits_estimated, credits_charged, status, started_at, finished_at)
               values ($1, $2, 'https://youtu.be/test', 3, 3, $3, 'completed',
                       now() - $4::text::interval - make_interval(mins => $5),
                       now() - $4::text::interval)""",
            *account, charged, ago, minutes,
        )


async def test_the_usual_wait_is_measured_on_the_last_videos_and_never_guessed(
    service, db_pool, account
):
    for minutes in (11, 12, 18, 40):
        await made(db_pool, account, minutes)
    # One that gave nothing, and one of last month, say nothing of the next one.
    await made(db_pool, account, 2, charged=0)
    await made(db_pool, account, 90, ago="30 days")
    assert (await ask())["minutes"] is None
    await made(db_pool, account, 14)
    assert (await ask())["minutes"] == 15


@pytest.mark.parametrize(
    ("status", "worker"),
    [
        (None, "silent"),
        ({"state": "paused", "credit": "low"}, "paused"),
        (ConnectionError("redis"), "silent"),
        ("not the expected shape", "silent"),
        ({"state": "a state added later", "credit": "ok"}, "silent"),
    ],
)
async def test_a_worker_that_cannot_work_turns_health_red(service, status, worker):
    service.status = status
    answer = await ask()
    assert (answer["status"], answer["worker"]) == ("degraded", worker)


async def test_low_credit_is_told_without_turning_health_red(service):
    service.status = {"state": "ready", "credit": "low"}
    answer = await ask()
    assert (answer["status"], answer["credit"]) == ("ok", "low")


@pytest.mark.parametrize(
    ("status", "error_code", "ended", "videos"),
    [
        ("failed", "internal_error", "10 minutes", "failing"),
        ("failed", "provider_unavailable", "44 minutes", "failing"),
        ("failed", "a_code_added_later", "1 minute", "failing"),
        ("completed", "clips_missing", "1 minute", "failing"),
        ("failed", "internal_error", "3 hours", "ok"),
        ("failed", "no_clips_selected", "1 minute", "ok"),
        ("failed", "no_speech", "1 minute", "ok"),
        ("failed", "video_too_long", "1 minute", "ok"),
        ("failed", "download_failed", "1 minute", "ok"),
        ("failed", "insufficient_credits", "1 minute", "ok"),
    ],
)
async def test_a_video_lost_by_our_fault_turns_health_red(
    service, db_pool, account, status, error_code, ended, videos
):
    await video(db_pool, account, status, error_code, ended=ended)
    await video(db_pool, account, "completed")
    answer = await ask()
    assert answer["videos"] == videos
    assert answer["status"] == ("ok" if videos == "ok" else "degraded")


async def test_a_video_waiting_for_an_hour_turns_health_red(service, db_pool, account):
    await video(db_pool, account, "queued", queued="50 minutes")
    assert (await ask())["status"] == "ok"
    await video(db_pool, account, "queued", queued="61 minutes")
    assert await ask() == {
        "status": "degraded", "worker": "ready", "videos": "late", "credit": "ok",
        "minutes": None,
    }


@pytest.mark.parametrize(
    ("ahead", "videos"),
    [
        (("rendering", {"started": "30 minutes"}), "ok"),
        (("completed", {"started": "80 minutes", "ended": "40 minutes"}), "ok"),
        (("rendering", {"started": "61 minutes"}), "late"),
        (("completed", {"started": "2 hours", "ended": "61 minutes"}), "late"),
        (("canceled", {"ended": "5 minutes"}), "late"),  # its owner gave up: nobody worked
    ],
)
async def test_a_long_queue_that_moves_is_not_an_outage(service, db_pool, account, ahead, videos):
    status, times = ahead
    await video(db_pool, account, status, queued="4 hours", **times)
    await video(db_pool, account, "queued", queued="3 hours")
    assert (await health.health())["videos"] == videos


async def test_a_database_out_of_reach_turns_health_red(service, monkeypatch):
    def unreachable():
        raise RuntimeError("DB pool is not initialised.")

    monkeypatch.setattr(service_state, "get_pool", unreachable)
    answer = await ask()
    assert (answer["status"], answer["videos"]) == ("degraded", "unknown")


async def test_health_is_computed_once_for_a_burst_of_requests(service, monkeypatch):
    monkeypatch.setattr(service_state, "CACHE_SECONDS", 10)
    service_state.forget()
    first = await ask()
    service.status = None
    assert await ask() == first
    service_state.forget()
    assert (await ask())["worker"] == "silent"
