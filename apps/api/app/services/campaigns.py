from __future__ import annotations

import asyncpg

from ..schemas import Campaign, CampaignCreate
from . import video_links

_SHOWN = "id, name, audience, niche, tone, goal, avoid_topics, example_hooks, origin, created_at"


async def list_campaigns(conn: asyncpg.Connection, user_id: str) -> list[Campaign]:
    rows = await conn.fetch(
        f"select {_SHOWN} from campaigns where user_id = $1 order by created_at desc", user_id
    )
    return [_shown(row) for row in rows]


async def create_campaign(
    conn: asyncpg.Connection, *, user_id: str, payload: CampaignCreate
) -> Campaign:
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
    conn: asyncpg.Connection, *, user_id: str, campaign_id: str
) -> Campaign | None:
    row = await conn.fetchrow(
        f"select {_SHOWN} from campaigns where id = $1 and user_id = $2", campaign_id, user_id
    )
    return _shown(row) if row else None


async def of_video(conn: asyncpg.Connection, *, user_id: str, source_url: str) -> str:
    """The campaign of a video sent without one: the one made for it, the first time it was sent.

    Its name is a short link until the worker has read the title. Call it under the lock of the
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
            "insert into campaigns (user_id, name, origin) values ($1, $2, 'video') returning id",
            user_id,
            video_links.short(source_url),
        )
    )


def _shown(row: asyncpg.Record) -> Campaign:
    return Campaign.model_validate({**row, "id": str(row["id"])})
