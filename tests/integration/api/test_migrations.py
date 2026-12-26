"""Migrations played with the rights they have on Supabase, not with a superuser's."""

from __future__ import annotations

import pytest
from apply_schema import migrations, play_migrations

# Older files are applied everywhere already, and were not written to be played twice.
FIRST_REPLAYABLE = "20261222100000"


@pytest.mark.asyncio
async def test_a_release_can_be_played_again_and_keeps_the_settings_made_since(db_pool, account):
    """A step of the release is repeated, or the release is taken back and put online again."""
    async with db_pool.acquire() as conn:

        async def seen():
            return await conn.fetchrow(
                """select (select jsonb_agg(to_jsonb(p) - 'updated_at' order by code)
                             from plan_definitions p),
                          (select jsonb_agg(l order by id) from credit_ledger l),
                          (select jsonb_agg(s order by id) from subscriptions s),
                          (select count(*) from trial_claims)"""
            )

        await conn.execute(
            """update plan_definitions set credits_per_period = 3, is_active = false
                where code = 'trial'"""
        )
        before = await seen()
        await play_migrations(conn, [m for m in migrations() if m.name >= FIRST_REPLAYABLE])
        assert await seen() == before
