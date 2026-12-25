"""Clients cannot write feedback themselves: this route is where ownership is checked."""

from uuid import uuid4

import httpx
import pytest
from app.auth import CurrentUser, current_user
from app.routers import feedback
from fastapi import FastAPI

pytestmark = pytest.mark.asyncio


async def test_feedback_is_left_on_ones_own_clips_only(db_pool, account, monkeypatch):
    monkeypatch.setattr(feedback, "get_pool", lambda: db_pool)
    monkeypatch.setattr(feedback.analytics, "fire_and_forget", lambda event: event.close())
    async with db_pool.acquire() as conn:
        clip = await conn.fetchval(
            """with job as (insert into jobs (user_id, campaign_id, source_url,
                              target_clip_count, credits_estimated)
                            values ($1, $2, 'https://youtu.be/note', 1, 1) returning id)
               insert into clips (job_id, user_id, idx, r2_key, start_seconds, end_seconds)
               select id, $1, 0, 'clips/0.mp4', 1, 20 from job returning id""",
            account[0],
            account[1],
        )
    app = FastAPI()
    app.include_router(feedback.router)
    seen = []
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        for visitor in (account[0], uuid4()):
            app.dependency_overrides[current_user] = lambda who=visitor: CurrentUser(
                user_id=str(who), email=None, role="authenticated"
            )
            answer = await client.post(f"/clips/{clip}/feedback", json={"kind": "good"})
            seen.append((answer.status_code, answer.json().get("detail")))
    assert seen == [(201, None), (404, "clip_not_found")]
    async with db_pool.acquire() as conn:
        rows = await conn.fetch("select user_id from campaign_feedback")
    assert [r["user_id"] for r in rows] == [account[0]]
