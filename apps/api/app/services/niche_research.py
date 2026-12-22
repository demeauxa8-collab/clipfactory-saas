from __future__ import annotations

import json
import unicodedata
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import asyncpg
import redis.asyncio as redis_async
import structlog
from redis.exceptions import RedisError

from ..niche_schemas import ResearchCreate, ResearchDecisions
from ..niche_settings import NicheSettings

log = structlog.get_logger()
QUEUE_KEY = "clipfactory:niche:queue"


class NicheError(RuntimeError):
    def __init__(self, code: str, message: str, status: int = 422) -> None:
        super().__init__(message)
        self.code, self.status = code, status


def _json(value):
    return json.loads(value) if isinstance(value, str) else value


def _normalize(value: str) -> str:
    value = " ".join(unicodedata.normalize("NFKC", value).casefold().split())
    if not value or len(value) > 120 or any(unicodedata.category(c).startswith("C") for c in value):
        raise NicheError("niche_required", "La campagne doit préciser une niche valide.")
    return value


def _run(row) -> dict:
    # Do not expose audit payloads or internal cache source identifiers.
    fields = (
        "id",
        "campaign_id",
        "niche_key",
        "lang",
        "status",
        "current_step",
        "cost_usd",
        "max_cost_usd",
        "youtube_quota_units",
        "error_code",
        "error_message",
        "cache_hit",
        "inspiration_urls",
        "created_at",
        "started_at",
        "finished_at",
        "expires_at",
    )
    return {key: row[key] for key in fields}


async def enqueue_research(run_id: UUID, redis_url: str) -> None:
    client = redis_async.from_url(
        redis_url, decode_responses=True, socket_connect_timeout=3, socket_timeout=3
    )
    try:
        await client.rpush(QUEUE_KEY, str(run_id))
    except RedisError:
        # DB is the durable outbox. Worker polls queued research rows if Redis is
        # unavailable; it never consults video jobs or their queue.
        log.warning("niche.queue_notification_failed", run_id=str(run_id), recovery="database_poll")
    finally:
        await client.aclose()


async def _reserve_daily_capacity(
    conn: asyncpg.Connection, *, run_id: UUID, user_id: str, settings: NicheSettings
) -> None:
    """Count this run against the daily ceilings, or refuse it. One admission at a time.

    A run weighs its maximum cost until the worker settles it, and counts today when it
    was admitted, started or is still active today. Days follow YouTube's quota, which
    resets at midnight Pacific time.
    """
    await conn.execute("select pg_advisory_xact_lock(hashtext('niche_research_admission'))")
    today = await conn.fetchrow(
        """
        select count(*) filter (where u.user_id = $1) as own_runs, count(*) as runs,
               coalesce(sum(u.reserved_usd), 0) as reserved
          from niche_research_usage u left join niche_research_runs r on r.id = u.run_id
         where greatest(u.admitted_at, r.started_at) >=
               date_trunc('day', now() at time zone 'America/Los_Angeles')
                 at time zone 'America/Los_Angeles'
            or r.status in ('queued', 'collecting', 'synthesizing')
    """,
        user_id,
    )
    if today["own_runs"] >= settings.niche_daily_runs_per_account:
        raise NicheError(
            "niche_daily_limit",
            "Limite quotidienne de recherches atteinte. Réessayez demain.",
            429,
        )
    if (
        today["runs"] >= settings.niche_daily_runs
        or today["reserved"] + settings.niche_max_cost_usd > settings.niche_daily_cost_usd
    ):
        log.warning("niche.daily_capacity_reached", runs=today["runs"], usd=str(today["reserved"]))
        raise NicheError(
            "niche_daily_capacity",
            "La recherche de niche est complète pour aujourd'hui. Réessayez demain.",
            429,
        )
    await conn.execute(
        "insert into niche_research_usage(run_id, user_id, reserved_usd) values ($1, $2, $3)",
        run_id,
        user_id,
        settings.niche_max_cost_usd,
    )


async def create_research(
    conn: asyncpg.Connection,
    *,
    user_id: str,
    campaign_id: UUID,
    lang: str,
    settings: NicheSettings,
    inspiration_urls: list[str] | None = None,
) -> dict:
    if not settings.niche_research_enabled:
        raise NicheError(
            "niche_research_unavailable",
            "La recherche de niche n'est pas disponible pour le moment.",
            503,
        )
    if lang not in ("fr", "en"):
        raise NicheError("niche_invalid_language", "Langue non prise en charge.")
    inspiration_urls = ResearchCreate(
        lang=lang, inspiration_urls=inspiration_urls or []
    ).inspiration_urls
    async with conn.transaction():
        campaign = await conn.fetchrow(
            "select id, niche from campaigns where id = $1 and user_id = $2 for update",
            campaign_id,
            user_id,
        )
        if campaign is None:
            raise NicheError("campaign_not_found", "Campagne introuvable.", 404)
        niche = _normalize(campaign["niche"])
        active = await conn.fetchrow(
            """select * from niche_research_runs where campaign_id = $1
               and status in ('queued','collecting','synthesizing')""",
            campaign_id,
        )
        if active:
            if (
                active["niche_key"] != niche
                or active["lang"] != lang
                or active["inspiration_urls"] != inspiration_urls
            ):
                raise NicheError(
                    "niche_research_in_progress",
                    "Une recherche est déjà en cours pour cette campagne.",
                    409,
                )
            return _run(active)
        # Cache is generic: only niche + language are ever sent to providers.
        # Owner, campaign brief, and decisions are never shared through it.
        cached = await conn.fetchrow(
            """
            select r.*, p.profile from niche_research_runs r
              join niche_profiles p on p.run_id = r.id
             where r.niche_key = $1 and r.lang = $2 and r.status = 'completed'
               and cardinality(r.inspiration_urls) = 0 and not $3::boolean
               and p.profile->>'schema_version' = '3'
               and r.expires_at > now() and p.expires_at > now()
               and exists (select 1 from niche_evidence e where e.run_id = r.id)
               and not exists (select 1 from niche_evidence e
                                where e.run_id = r.id and e.expires_at <= now())
             order by r.created_at desc limit 1
        """,
            niche,
            lang,
            bool(inspiration_urls),
        )
        run_id = uuid4()
        if cached is None:
            await _reserve_daily_capacity(conn, run_id=run_id, user_id=user_id, settings=settings)
        expiry = (
            min(cached["expires_at"], datetime.now(UTC) + timedelta(days=settings.niche_cache_days))
            if cached
            else datetime.now(UTC) + timedelta(days=settings.niche_cache_days)
        )
        row = await conn.fetchrow(
            """
            insert into niche_research_runs
              (id,campaign_id,niche_key,lang,max_cost_usd,expires_at,
               status,current_step,cache_hit,finished_at,inspiration_urls)
            values ($1,$2,$3,$4,$5,$6,$7,$7,$8,case when $8 then now() else null end,$9) returning *
        """,
            run_id,
            campaign_id,
            niche,
            lang,
            settings.niche_max_cost_usd,
            expiry,
            "completed" if cached else "queued",
            bool(cached),
            inspiration_urls,
        )
        if cached:
            evidence = await conn.fetch(
                "select * from niche_evidence where run_id = $1", cached["id"]
            )
            remap = {str(e["id"]): str(uuid4()) for e in evidence}
            profile = _json(cached["profile"])
            for item in profile["items"]:
                remap[item["id"]] = str(uuid4())

            def rebind(value):
                if isinstance(value, dict):
                    return {k: rebind(v) for k, v in value.items()}
                if isinstance(value, list):
                    return [rebind(v) for v in value]
                return remap.get(value, value) if isinstance(value, str) else value

            for e in evidence:
                await conn.execute(
                    """
                    insert into niche_evidence
                      (id,run_id,kind,url,title,channel,published_at,
                       metrics,fetched_at,expires_at,excerpt,content_hash,source,provider,analysis)
                    values ($1,$2,$3,$4,$5,$6,$7,$8::jsonb,$9,$10,$11,$12,$13,$14,$15::jsonb)
                """,
                    UUID(remap[str(e["id"])]),
                    run_id,
                    e["kind"],
                    e["url"],
                    e["title"],
                    e["channel"],
                    e["published_at"],
                    e["metrics"],
                    e["fetched_at"],
                    e["expires_at"],
                    e["excerpt"],
                    e["content_hash"],
                    e["source"],
                    e["provider"],
                    e["analysis"],
                )
            profile = rebind(profile)
            profile["decisions"] = {}
            profile["expires_at"] = expiry.isoformat()
            await conn.execute(
                "insert into niche_profiles(run_id,campaign_id,profile,expires_at) "
                "values ($1,$2,$3::jsonb,$4)",
                run_id,
                campaign_id,
                json.dumps(profile),
                expiry,
            )
        return _run(row)


async def get_research(conn: asyncpg.Connection, *, user_id: str, run_id: UUID) -> dict:
    row = await conn.fetchrow(
        "select r.* from niche_research_runs r join campaigns c on c.id = r.campaign_id "
        "where r.id = $1 and c.user_id = $2",
        run_id,
        user_id,
    )
    if row is None:
        raise NicheError("niche_research_not_found", "Recherche introuvable.", 404)
    result = _run(row)
    profile = await conn.fetchrow(
        """
        select profile, decisions from niche_profiles p where run_id = $1 and expires_at > now()
        and not exists(select 1 from niche_evidence e
                        where e.run_id = p.run_id and e.expires_at <= now())
    """,
        run_id,
    )
    result["profile"] = (
        {**_json(profile["profile"]), "decisions": _json(profile["decisions"])} if profile else None
    )
    if row["expires_at"] <= datetime.now(UTC) and row["status"] in ("completed", "partial"):
        result["status"], result["current_step"] = "expired", "expired"
    result["evidence"] = [
        dict(e)
        for e in await conn.fetch(
            "select id, kind, url, title, channel, published_at, metrics, "
            "source, provider, analysis, "
            "fetched_at, expires_at, excerpt from niche_evidence "
            "where run_id = $1 and expires_at > now() order by id",
            run_id,
        )
    ]
    for item in result["evidence"]:
        item["metrics"] = _json(item["metrics"])
        item["analysis"] = _json(item["analysis"])
        item["platform"] = {
            "youtube_video": "youtube",
            "youtube_short": "youtube",
            "tiktok_video": "tiktok",
            "instagram_reel": "instagram",
            "web_page": "web",
        }[item["kind"]]
    result["cost_kind"] = "reserved_upper_estimate_usd"
    return result


async def save_decisions(
    conn: asyncpg.Connection, *, user_id: str, run_id: UUID, payload: ResearchDecisions
) -> dict:
    async with conn.transaction():
        # Ownership is checked even though the backend bypasses RLS.
        current = await get_research(conn, user_id=user_id, run_id=run_id)
        if current["profile"] is None:
            raise NicheError("niche_profile_not_ready", "Profil indisponible ou expiré.", 409)
        row = await conn.fetchrow(
            "select profile, decisions from niche_profiles "
            "where run_id = $1 and expires_at > now() for update",
            run_id,
        )
        if row is None:
            raise NicheError("niche_profile_not_ready", "Profil indisponible ou expiré.", 409)
        valid = {item["id"] for item in _json(row["profile"])["items"]}
        ids = [str(d.item_id) for d in payload.decisions]
        if len(set(ids)) != len(ids) or set(ids) - valid:
            raise NicheError(
                "niche_invalid_decision",
                "Chaque décision doit viser un élément distinct du profil.",
            )
        decisions = {
            **_json(row["decisions"]),
            **{str(d.item_id): d.decision for d in payload.decisions},
        }
        await conn.execute(
            "update niche_profiles set decisions = $2::jsonb where run_id = $1",
            run_id,
            json.dumps(decisions),
        )
    return await get_research(conn, user_id=user_id, run_id=run_id)
