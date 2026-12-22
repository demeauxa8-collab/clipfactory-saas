"""The free trial lets people watch clips, not take the files away."""

from __future__ import annotations

from collections.abc import Collection
from uuid import UUID

import asyncpg


async def trial_locked(conn: asyncpg.Connection, clip_ids: Collection[UUID]) -> set[UUID]:
    """Clips made by an account on the trial: the ones GET /clips/{id}/download refuses.

    trial_entitlements comes with the billing migrations (20261222100100_free_trial.sql).
    A database without them has no trial, so nothing is locked.
    """
    if not await conn.fetchval("select to_regclass('public.trial_entitlements')"):
        return set()
    rows = await conn.fetch(
        """
        select c.id from public.clips c join public.trial_entitlements t on t.user_id=c.user_id
        where c.id=any($1::uuid[])
        """,
        list(clip_ids),
    )
    return {row["id"] for row in rows}
