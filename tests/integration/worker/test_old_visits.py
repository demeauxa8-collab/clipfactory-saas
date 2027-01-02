"""The pages that somebody opened months ago go; what they did, and all that we wrote, stays."""

import asyncio
import json

import pytest
from app import analytics

pytestmark = pytest.mark.asyncio


async def test_only_the_pages_opened_long_ago_go(db_pool, account, monkeypatch):
    monkeypatch.setattr(analytics, "AT_ONCE", 2)
    for source, name, said in (
        ("web", "pageview", {"path": "/app"}),
        ("web", "pageview", {"path": "/", "de": "tiktok"}),
        ("web", "clip_refused", {}),
        ("api", "campaign_created", {}),
        ("worker", "letter_sent", {}),
    ):
        for days in (1, 89, 91, 200, 400):
            await db_pool.execute(
                """insert into analytics_events
                     (user_id, source, event_name, properties, created_at)
                   values ($1, $2, $3, $4::jsonb, now() - $5 * interval '1 day')""",
                account[0], source, name, json.dumps(said), days,
            )
    assert await analytics.forget_old_visits(db_pool, 90) == 3
    left = await db_pool.fetch(
        """select event_name, count(*)::int as lines, bool_or(properties ? 'de') as brought
             from analytics_events group by 1 order by 1"""
    )
    assert [tuple(row) for row in left] == [
        ("campaign_created", 5, False), ("clip_refused", 5, False),
        ("letter_sent", 5, False), ("pageview", 7, True)]
    assert await analytics.forget_old_visits(db_pool, 90) == 0


async def test_a_database_that_refuses_does_not_end_the_worker(monkeypatch):
    async def refuses(*_):
        stop.set()
        raise OSError("closed")

    stop = asyncio.Event()
    monkeypatch.setattr(analytics, "forget_old_visits", refuses)
    await asyncio.wait_for(analytics.keep_forgetting(None, 90, stop), 2)
