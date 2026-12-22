from __future__ import annotations

import json
from decimal import Decimal
from uuid import UUID

import asyncpg

from .models import Evidence


class ResearchRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def claim(self, run_id: UUID | None = None):
        async with self.pool.acquire() as conn, conn.transaction():
            row = await conn.fetchrow(
                """
                select * from niche_research_runs where status = 'queued' and expires_at > now()
                  and ($1::uuid is null or id = $1) order by created_at
                  for update skip locked limit 1
            """,
                run_id,
            )
            if row is None:
                return None
            return await conn.fetchrow(
                """
                update niche_research_runs set status = 'collecting',
                    current_step = 'youtube', started_at = now()
                 where id = $1 returning *
            """,
                row["id"],
            )

    async def checkpoint(self, run_id: UUID, cost: Decimal, quota: int) -> None:
        async with self.pool.acquire() as conn:
            await conn.execute(
                "update niche_research_runs set cost_usd = $2, youtube_quota_units = $3 "
                "where id = $1",
                run_id,
                cost,
                quota,
            )

    async def step(self, run_id: UUID, step: str) -> None:
        async with self.pool.acquire() as conn:
            await conn.execute(
                "update niche_research_runs set current_step = $2, status = "
                "case when $2 = 'synthesis' then 'synthesizing' else status end where id = $1",
                run_id,
                step,
            )

    async def evidence(self, run_id: UUID, evidence: list[Evidence]) -> None:
        async with self.pool.acquire() as conn, conn.transaction():
            for e in evidence:
                await conn.execute(
                    """
                    insert into niche_evidence
                      (id,run_id,kind,url,title,channel,published_at,
                       metrics,fetched_at,expires_at,excerpt,content_hash,source,provider,analysis)
                    values ($1,$2,$3,$4,$5,$6,$7,$8::jsonb,$9,$10,$11,$12,$13,$14,$15::jsonb)
                    on conflict (run_id,url) do update
                      set kind = excluded.kind, analysis = excluded.analysis,
                          content_hash = excluded.content_hash
                """,
                    e.id,
                    run_id,
                    e.kind,
                    e.url,
                    e.title,
                    e.channel,
                    e.published_at,
                    json.dumps(e.metrics),
                    e.fetched_at,
                    e.expires_at,
                    e.excerpt,
                    e.content_hash,
                    e.source,
                    e.provider,
                    e.analysis.model_dump_json(),
                )

    async def finish(
        self,
        run,
        *,
        status: str,
        profile: dict | None = None,
        error_code: str | None = None,
        audit: dict | None = None,
    ) -> None:
        message = None
        if error_code:
            message = (
                "Research incomplete. Review the available sources."
                if run.get("lang") == "en"
                else "Recherche incomplète. Consultez les sources disponibles."
            )
        async with self.pool.acquire() as conn, conn.transaction():
            # A run ends once: a stop arriving late must not rewrite a published result.
            ended = await conn.execute(
                """
                update niche_research_runs set status = $2, current_step = $2, finished_at = now(),
                    error_code = $3, error_message = $4, audit = $5::jsonb
                 where id = $1 and finished_at is null
            """,
                run["id"],
                status,
                error_code,
                message,
                json.dumps(audit or {}),
            )
            if ended == "UPDATE 0":
                return
            if profile is not None:
                await conn.execute(
                    """
                    insert into niche_profiles (run_id,campaign_id,profile,expires_at)
                    values ($1,$2,$3::jsonb,$4)
                """,
                    run["id"],
                    run["campaign_id"],
                    json.dumps(profile),
                    run["expires_at"],
                )
            # The daily ceiling held the run's maximum; keep what it really reserved.
            await conn.execute(
                """
                update niche_research_usage u set reserved_usd = r.cost_usd
                  from niche_research_runs r where r.id = $1 and u.run_id = r.id
            """,
                run["id"],
            )

    async def maintenance(self, run_timeout_seconds: float) -> None:
        async with self.pool.acquire() as conn, conn.transaction():
            await conn.execute("select public.purge_expired_niche_data()")
            await conn.execute(
                "delete from niche_research_usage where admitted_at < now() - interval '30 days'"
            )
            # A crashed paid attempt is never silently replayed.
            await conn.execute(
                """
                update niche_research_runs set status = 'interrupted', current_step = 'interrupted',
                    error_code = 'niche_worker_interrupted', finished_at = now()
                 where status in ('collecting','synthesizing')
                   and started_at < now() - ($1::double precision * interval '1 second')
            """,
                run_timeout_seconds + 60,
            )
