"""The free trial: one video on the house, previews free, downloads paid.

The rules live in SQL (db/migrations/20261222100100_free_trial.sql):
``grant_trial()`` decides who gets the trial, the ``trial_entitlements`` view
says who is on it and whether the free video is used. This module reads them.
"""

from __future__ import annotations

import asyncpg

TRIAL_PLAN_CODE = "trial"


async def trial_entitlement(conn: asyncpg.Connection, user_id: str) -> asyncpg.Record | None:
    """Trial limits of an account without a paid plan, or None if it has no trial."""
    return await conn.fetchrow(
        """
        select plan_code, max_video_minutes, max_clips_per_video,
               max_concurrent_jobs, max_series_sources, trial_used
          from trial_entitlements
         where user_id = $1
        """,
        user_id,
    )


async def grant_trial(conn: asyncpg.Connection, user_id: str) -> str:
    """Grant the trial if the account is eligible; returns what happened.

    The signup trigger already does this. Calling it again is a no-op for
    granted or ineligible accounts and repairs a grant that failed at signup.
    """
    return str(await conn.fetchval("select public.grant_trial($1::uuid)", user_id))
