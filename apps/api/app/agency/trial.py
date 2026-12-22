"""The free trial lets people watch clips, not take the files away."""

from __future__ import annotations

from collections.abc import Collection
from uuid import UUID

import asyncpg

from .access import fail


async def trial_locked(conn: asyncpg.Connection, clip_ids: Collection[UUID | str]) -> set[UUID]:
    """Clips made by an account on the trial, unless they are for an agency that pays.

    Until organizations have their own billing, the plan of an agency is the plan of
    one of its owners.

    trial_entitlements comes with the billing migrations (20261222100100_free_trial.sql).
    A database without them has no trial, so nothing is locked.
    """
    if not await conn.fetchval("select to_regclass('public.trial_entitlements')"):
        return set()
    rows = await conn.fetch(
        """
        select c.id from public.clips c join public.trial_entitlements t on t.user_id=c.user_id
        join public.jobs j on j.id=c.job_id
        where c.id=any($1::uuid[]) and not exists (
            select 1 from public.campaigns p
            join public.organizations o on o.id=p.org_id and o.kind='agency'
            join public.organization_members m on m.org_id=o.id and m.role='owner'
            join public.subscriptions s on s.user_id=m.user_id
                and s.status in ('trialing','active')
            where p.id=j.campaign_id
        )
        """,
        list(clip_ids),
    )
    return {row["id"] for row in rows}


async def require_download(conn: asyncpg.Connection, clip_ids: Collection[UUID | str]) -> None:
    if await trial_locked(conn, clip_ids):
        fail(
            "upgrade_required",
            "Downloads come with a paid plan. The preview stays free.",
            402,
        )
