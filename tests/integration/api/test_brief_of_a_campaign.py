"""The brief a clipper pastes for the campaign they clip for: which videos are made with it."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from app.auth import current_user
from app.rate_limit import limiter
from app.routers import campaigns as campaigns_router
from app.routers import jobs as jobs_router
from app.routers import series as series_router
from app.services import jobs
from apply_schema import play_migrations
from fastapi import FastAPI

pytestmark = pytest.mark.asyncio

DB = Path(__file__).resolve().parents[3] / "db"
FILE = "20261231090000_brief_of_a_campaign.sql"
A, B = "https://youtu.be/aaaaaaaaaaa", "https://youtu.be/bbbbbbbbbbb"
BRIEF = "Clips: 15 to 45 s\nTag @tidehouse.radio 🌊"


@pytest.fixture
def send(db_pool, account, monkeypatch):
    """Sends videos as the site does, one after the other. The briefs they were made with."""
    app = FastAPI()
    app.state.limiter = limiter
    app.dependency_overrides[current_user] = lambda: SimpleNamespace(user_id=str(account[0]))
    monkeypatch.setattr(limiter, "enabled", False)
    monkeypatch.setattr(jobs.queue_svc, "enqueue_job", AsyncMock())
    for router in (campaigns_router, jobs_router, series_router):
        monkeypatch.setattr(router, "get_pool", lambda: db_pool)
        monkeypatch.setattr(router.analytics, "fire_and_forget", lambda coroutine: coroutine.close())
        app.include_router(router.router)

    async def send(*links, status=201, **more):
        path, sent = "/series", {"source_urls": list(links)}
        if len(links) == 1:
            path, sent = "/jobs", {"source_url": links[0]}
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://api"
        ) as http:
            answer = await http.post(path, json={**sent, "target_clip_count": 1, **more})
        assert answer.status_code == status, answer.text
        if status != 201:
            return answer.json()
        made = [job["id"] for job in answer.json().get("jobs", [answer.json()])]
        kept = await db_pool.fetch(
            "select posting_brief from jobs where id = any($1::uuid[]) order by series_position", made
        )
        await db_pool.execute("update jobs set status = 'completed'")  # the next one may be sent
        return [row["posting_brief"] for row in kept]

    return send


async def test_a_video_is_made_with_the_brief_pasted_with_its_link(send):
    assert await send(A) == [None]
    assert await send(A, posting_brief=f"  {BRIEF}\n") == [BRIEF]
    assert await send(A) == [BRIEF]  # sent again, as it was asked for the first time
    assert await send(B) == [None]  # another video has nothing to do with it
    assert await send(A, posting_brief=" ") == [None]  # taken away
    assert await send(A) == [None]


async def test_every_video_of_a_series_is_made_with_it(db_pool, send):
    await db_pool.execute("update subscriptions set plan_code = 'pro'")  # series are for Pro
    assert await send(A, B, posting_brief=BRIEF) == [BRIEF, BRIEF]
    assert await send(A, B, posting_brief="") == [None, None]
    assert await send(A, posting_brief=BRIEF) == [BRIEF]
    # they share the place of the first one, not its brief
    assert await send(A, B) == [BRIEF, None]


async def test_a_campaign_its_owner_opened_keeps_the_last_brief_it_was_given(
    db_pool, account, send
):
    async def campaign():
        return await db_pool.fetchval(
            "select posting_brief from campaigns where id = $1", account[1]
        )

    ours = {"campaign_id": str(account[1])}
    assert await send(A, **ours) == [None]
    assert await send(A, posting_brief=BRIEF, **ours) == [BRIEF] and await campaign() == BRIEF
    assert await send(B, **ours) == [BRIEF]
    assert await send(B, posting_brief="45 s max", **ours) == ["45 s max"]
    assert await send(A, **ours) == ["45 s max"] and await campaign() == "45 s max"
    assert await send(A, posting_brief="", **ours) == [None] and await campaign() is None
    assert await send(B) == [None]  # outside of the campaign


async def test_what_a_database_cannot_keep_is_taken_out_and_too_long_is_said(db_pool, send):
    assert await send(A, posting_brief="15 s\x00 min") == ["15 s min"]
    fault = await send(A, posting_brief="x" * 6001, status=422)
    assert [(one["loc"], one["msg"]) for one in fault["detail"]] == [
        (["body", "posting_brief"], "String should have at most 6000 characters")
    ]
    assert await send(A, posting_brief="🌊" * 6000) == ["🌊" * 6000]


@pytest.mark.parametrize("db_pool", [FILE], indirect=True)
async def test_the_way_back_forgets_the_briefs_and_nothing_else(db_pool, account):
    async with db_pool.acquire() as conn:
        await conn.execute(
            """insert into jobs (user_id, campaign_id, source_url, target_clip_count,
                                 credits_estimated)
               values ($1, $2, 'https://youtu.be/test', 1, 1)""",
            *account,
        )
        before = [await conn.fetchrow(f"select * from {table}") for table in ("jobs", "campaigns")]
        there, back = DB / "migrations" / FILE, DB / "rollbacks" / FILE
        await play_migrations(conn, [there, there])  # a step of a release may be repeated
        await conn.execute("update jobs set posting_brief = 'x', posting_rules = '[]'")
        await conn.execute("update campaigns set posting_brief = 'x'")
        await play_migrations(conn, [back, back])
        after = [await conn.fetchrow(f"select * from {table}") for table in ("jobs", "campaigns")]
        for old, new in zip(before, after, strict=True):
            assert {**old, "updated_at": 0} == {**new, "updated_at": 0}
        await play_migrations(conn, [there])
        assert await conn.fetchval("select posting_brief from jobs") is None
