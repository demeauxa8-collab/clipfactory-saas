from __future__ import annotations

from uuid import UUID

import asyncpg

from ..schemas import Campaign, CampaignCreate
from ..settings import get_settings
from . import video_links

_SHOWN = "id, name, audience, niche, tone, goal, avoid_topics, example_hooks, origin, created_at"


class TooManyCampaigns(Exception):
    """This account has as many campaigns as one may have."""


async def list_campaigns(conn: asyncpg.Connection, user_id: str) -> list[Campaign]:
    rows = await conn.fetch(
        f"""select {_SHOWN} from campaigns where user_id = $1
             order by origin = 'owner' desc, created_at desc limit $2""",
        user_id,
        get_settings().campaigns_per_account,
    )
    return [_shown(row) for row in rows]


async def create_campaign(
    conn: asyncpg.Connection, *, user_id: str, payload: CampaignCreate
) -> Campaign:
    async with conn.transaction():
        # The lock of the account, as for its videos: two sent at once are counted one by one.
        await conn.execute("select pg_advisory_xact_lock(hashtext($1))", user_id)
        opened = await conn.fetchval(
            "select count(*) from campaigns where user_id = $1 and origin = 'owner'", user_id
        )
        if opened >= get_settings().campaigns_per_account:
            raise TooManyCampaigns
        row = await conn.fetchrow(
            f"""
            insert into campaigns
              (user_id, name, audience, niche, tone, goal, avoid_topics, example_hooks)
            values ($1, $2, $3, $4, $5, $6, $7, $8)
            returning {_SHOWN}
            """,
            user_id,
            payload.name,
            payload.audience,
            payload.niche,
            payload.tone,
            payload.goal,
            payload.avoid_topics,
            payload.example_hooks,
        )
    return _shown(row)


async def get_campaign(
    conn: asyncpg.Connection, *, user_id: str, campaign_id: UUID
) -> Campaign | None:
    row = await conn.fetchrow(
        f"select {_SHOWN} from campaigns where id = $1 and user_id = $2", campaign_id, user_id
    )
    return _shown(row) if row else None


async def of_video(
    conn: asyncpg.Connection, *, user_id: str, source_url: str, goal: str = ""
) -> str:
    """The campaign of a video sent without one: the one made for it, the first time it was sent.

    Its name is a short link until the worker has read the title. ``goal`` is what its clips are
    for, when the page it was sent from knows. Call it under the lock of the
    account: the same video sent twice at once must not get two.
    """
    known = await conn.fetchval(
        """
        select c.id
          from jobs j join campaigns c on c.id = j.campaign_id
         where j.user_id = $1 and j.source_url = $2 and c.origin = 'video'
         order by j.queued_at desc
         limit 1
        """,
        user_id,
        source_url,
    )
    return str(
        known
        or await conn.fetchval(
            """insert into campaigns (user_id, name, goal, origin)
               values ($1, $2, $3, 'video') returning id""",
            user_id,
            video_links.short(source_url),
            goal,
        )
    )


async def brief_for(
    conn: asyncpg.Connection, *, campaign_id: str, source_url: str, pasted: str | None
) -> str | None:
    """The brief a video is made with. A pasted one becomes the brief of the campaign, when its
    owner opened it; left out, it is the one that campaign has, or the one this video had."""
    if pasted is not None:
        await conn.execute(
            """
            update campaigns set posting_brief = nullif($2, '')
             where id = $1 and origin = 'owner' and posting_brief is distinct from nullif($2, '')
            """,
            campaign_id,
            pasted,
        )
        return pasted or None
    return await conn.fetchval(
        """
        select case when c.origin = 'owner' then c.posting_brief
                    else (select j.posting_brief from jobs j
                           where j.campaign_id = c.id and j.source_url = $2
                           order by j.queued_at desc limit 1)
               end
          from campaigns c where c.id = $1
        """,
        campaign_id,
        source_url,
    )


def _shown(row: asyncpg.Record) -> Campaign:
    return Campaign.model_validate({**row, "id": str(row["id"])})
