"""What is known of a video besides its picture and its sound, kept with it in the database.

Its title and its channel come from its page, and give their name to the campaign made for it. Its
dossier says who is in it, whom its clips are for and what already worked: its owner reads it, puts
it right (apps/api/app/services/dossiers.py), and their next video of the channel starts from it.
"""

from __future__ import annotations

import json
import textwrap
from collections.abc import Mapping
from typing import Any

import asyncpg
import structlog

from ..models import JobContext
from .job_memory import JobMemory
from .v4.campaign import Campaign, Page, corrected

NAME_CHARS = 80  # of a campaign (0002_campaigns_costs_vision.sql)

log = structlog.get_logger()


async def name_video(pool: asyncpg.Pool, ctx: JobContext) -> None:
    """The title and the channel of the video. A campaign made for it takes the title, as long as
    nobody has touched it since: not its owner, and not an earlier video."""
    page = Page.from_info(ctx.page)
    if not page.title:
        return
    await pool.execute(
        """
        with named as (
          update jobs set source_title = $3, source_channel = nullif($4, '')
           where id = $1 and worker_id = $2
          returning campaign_id
        )
        update campaigns c set name = $5
          from named
         where c.id = named.campaign_id and c.origin = 'video' and c.updated_at = c.created_at
        """,
        ctx.job_id,
        ctx.run_token,
        page.title,
        page.channel,
        _name(page.title),
    )


def _name(title: str) -> str:
    """Cut between two words, when the title has any."""
    short = textwrap.shorten(title, NAME_CHARS, placeholder="…")
    return short if short != "…" else title[: NAME_CHARS - 1] + "…"


async def keep_dossier(pool: asyncpg.Pool, ctx: JobContext, campaign: Campaign) -> None:
    await pool.execute(
        "update jobs set dossier = $3::jsonb where id = $1 and worker_id = $2",
        ctx.job_id,
        ctx.run_token,
        json.dumps(campaign.record(), ensure_ascii=False),
    )


async def keep_rules(pool: asyncpg.Pool, ctx: JobContext, rules: list[dict[str, Any]]) -> None:
    """What was understood of the brief of a campaign, shown while the clips are made."""
    await pool.execute(
        "update jobs set posting_rules = $3::jsonb where id = $1 and worker_id = $2",
        ctx.job_id,
        ctx.run_token,
        json.dumps(rules, ensure_ascii=False),
    )


async def known_before(
    pool: asyncpg.Pool, ctx: JobContext, memory: JobMemory
) -> tuple[Campaign | None, Mapping[str, Any]]:
    """What an earlier video of the same channel found, once put right by its owner; and, when it
    was this very video, what they put right, to put it right again.

    Every attempt starts from the same one: it is part of a question, and only the same question is
    free."""
    kept = memory.read("known")
    if kept is None:
        row = await pool.fetchrow(
            """
            select past.dossier, past.dossier_by_owner, past.source_url = job.source_url as again
              from jobs job
              join jobs past on past.user_id = job.user_id and past.id <> job.id
             where job.id = $1 and past.dossier is not null
               and (past.source_url = job.source_url or past.source_channel = job.source_channel)
             order by again desc, past.dossier_by_owner is null, past.queued_at desc
             limit 1
            """,
            ctx.job_id,
        )
        kept = {
            "found": json.loads(row["dossier"]),
            "by_owner": json.loads(row["dossier_by_owner"] or "{}"),
            "again": row["again"],
        } if row else {}
        memory.write("known", kept)
    if not kept:
        return None, {}
    try:
        known = corrected(Campaign.from_record(kept["found"]), kept["by_owner"])
    except (KeyError, TypeError) as exc:  # kept by another version: it is looked up again
        log.warning("pipeline.dossier_not_read", job_id=ctx.job_id, error=type(exc).__name__)
        return None, {}
    return known.beyond_this_video(), kept["by_owner"] if kept["again"] else {}
