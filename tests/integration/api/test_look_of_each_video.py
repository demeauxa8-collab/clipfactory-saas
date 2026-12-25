"""The owner of a video chooses how its clips are written, or leaves it to the worker."""

import re
from pathlib import Path
from types import SimpleNamespace
from typing import get_args
from unittest.mock import AsyncMock

import asyncpg
import httpx
import pytest
from app.auth import current_user
from app.rate_limit import limiter
from app.routers import jobs as jobs_router
from app.routers import series as series_router
from app.schemas import Look
from app.services import jobs
from apply_schema import play_migrations
from fastapi import FastAPI

pytestmark = pytest.mark.asyncio

DB = Path(__file__).resolve().parents[3] / "db"
FILE = "20261225230000_look_of_each_video.sql"
LINKS = ["https://youtu.be/aaaaaaaaaaa", "https://youtu.be/bbbbbbbbbbb"]
ASKED = {"/jobs": {"source_url": LINKS[0]}, "/series": {"source_urls": LINKS}}


@pytest.fixture
def send(db_pool, account, monkeypatch):
    """What a browser sends, to the real routes. The videos it makes, and what it answers."""
    app = FastAPI()
    app.state.limiter = limiter
    app.dependency_overrides[current_user] = lambda: SimpleNamespace(user_id=str(account[0]))
    monkeypatch.setattr(limiter, "enabled", False)
    monkeypatch.setattr(jobs.queue_svc, "enqueue_job", AsyncMock())
    for router in (jobs_router, series_router):
        monkeypatch.setattr(router, "get_pool", lambda: db_pool)
        monkeypatch.setattr(router.analytics, "fire_and_forget", lambda coroutine: coroutine.close())
        app.include_router(router.router)

    async def send(path, **more):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://api"
        ) as http:
            return await http.post(path, json={**ASKED[path], **more})

    return send


@pytest.mark.parametrize("path", ASKED)
async def test_every_video_keeps_the_look_its_owner_chose(db_pool, send, path):
    await db_pool.execute("update subscriptions set plan_code = 'pro'")  # series are for Pro
    for more in ({}, {"look": None}, *({"look": look} for look in get_args(Look))):
        answer = await send(path, **more)
        assert answer.status_code == 201, answer.text
        made = answer.json().get("jobs", [answer.json()])
        kept = await db_pool.fetch("select look from jobs")
        assert [job["look"] for job in made] == [row["look"] for row in kept]
        assert {row["look"] for row in kept} == {more.get("look")}
        await db_pool.execute("delete from jobs")  # the account may send the next one


@pytest.mark.parametrize("path", ASKED)
async def test_a_look_nobody_knows_is_refused_before_anything_is_written(db_pool, send, path):
    await db_pool.execute("update subscriptions set plan_code = 'pro'")
    for look in ("Brut", "", "affiche", ["brut"], 1):
        answer = await send(path, look=look)
        assert answer.status_code == 422, look
        assert [fault["loc"] for fault in answer.json()["detail"]] == [["body", "look"]]
    written = await db_pool.fetchrow(
        """select (select count(*) from jobs) as videos,
                  (select count(*) from campaigns where origin = 'video') as campaigns,
                  (select sum(delta) from credit_ledger) as clips"""
    )
    assert dict(written) == {"videos": 0, "campaigns": 0, "clips": 10}


async def test_the_database_takes_the_looks_of_the_api_and_no_other(db_pool, account):
    rule = await db_pool.fetchval(
        "select pg_get_constraintdef(oid) from pg_constraint where conname = 'jobs_look_known'"
    )
    assert re.findall(r"'(\w+)'", rule) == list(get_args(Look))
    with pytest.raises(asyncpg.CheckViolationError, match="jobs_look_known"):
        await db_pool.execute(
            """insert into jobs (user_id, source_url, target_clip_count, credits_estimated, look)
               values ($1, 'https://youtu.be/test', 1, 1, 'affiche')""",
            account[0],
        )


@pytest.mark.parametrize("db_pool", [FILE], indirect=True)
async def test_a_video_sent_before_the_looks_has_none_and_the_way_back_loses_no_video(
    db_pool, account
):
    async with db_pool.acquire() as conn:
        job_id = await conn.fetchval(
            """insert into jobs (user_id, source_url, target_clip_count, credits_estimated)
               values ($1, 'https://youtu.be/test', 1, 1) returning id""",
            account[0],
        )
        before = await conn.fetchrow("select * from jobs")
        there, back = DB / "migrations" / FILE, DB / "rollbacks" / FILE
        await play_migrations(conn, [there, there])  # a step of a release may be repeated
        assert (await jobs.get_job(conn, str(account[0]), str(job_id))).look is None
        await conn.execute("update jobs set look = 'brut'")
        await play_migrations(conn, [back, back])
        assert dict(await conn.fetchrow("select * from jobs")).keys() == dict(before).keys()
        await play_migrations(conn, [there])
        assert (await jobs.get_job(conn, str(account[0]), str(job_id))).look is None
