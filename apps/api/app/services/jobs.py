from __future__ import annotations

import asyncio
from datetime import datetime
from uuid import UUID

import asyncpg
import structlog

from ..schemas import JobCreate, JobOut
from ..settings import get_settings
from . import campaigns as campaigns_svc
from . import credits as credits_svc
from . import queue as queue_svc
from . import trial as trial_svc
from . import video_links

log = structlog.get_logger()

ENQUEUE_TIMEOUT_SECONDS = 3.0

# Watched or listened to in full, and nothing to make a clip of. A wrong link costs us
# nothing, and a failure of ours is not the customer's: neither counts.
EMPTY_VIDEO_CODES = ("no_speech", "no_clips_selected", "render_qc_failed", "video_too_heavy")
EMPTY_VIDEOS_PER_DAY = 5
# Whatever stopped it, a video whose clips were reserved has been analyzed, and paid for by us.
# When nobody answered us, it was not, and its owner sends it again as often as it takes.
AWAY_CODES = ("provider_unavailable", "network_unavailable")
STOPPED_VIDEOS_PER_DAY = 10
# Sent, then given up before their turn or not: no plan makes as many in a month.
SENT_VIDEOS_PER_DAY = 50
# Videos of one account that may wait behind the one being made, where a page lets them.
IN_LINE = 9

# Free trials of one e-mail domain in a day: whoever owns a domain has as many addresses as they
# like. Everybody shares those of the large mail services, which are left out of it.
TRIALS_OF_ONE_DOMAIN = 3
SHARED_MAIL = (
    r"^((gmail|googlemail|icloud|me|mac|aol|msn|mail|pm|proton|protonmail|duck|hey|fastmail|zoho"
    r"|ymail|tutanota)\.(com|me)"
    r"|(orange|wanadoo|free|sfr|neuf|laposte|bbox|numericable|aliceadsl|club-internet)\.(fr|net)"
    r"|(yahoo|hotmail|outlook|live|gmx)\.([a-z]{2,3}|com?\.[a-z]{2})|web\.de|qq\.com)$"
)
# What somebody had to buy: "studio.fr" in "a.b.studio.fr", "studio.co.uk" in "a.studio.co.uk".
BOUGHT = r"[^.@]+\.(?:(?:com?|org|net|ac|gov|edu)\.)?[^.@]+$"

# Held until the video is written: two trials sent together are counted one after the other.
TRIAL_PLACES_LOCK = "select pg_advisory_xact_lock(hashtext('trial-videos'))"


class JobError(Exception):
    """Domain error used to short-circuit job creation with a stable code.

    ``retry_at`` is when the same request will be accepted, when we know it.
    """

    def __init__(self, code: str, message: str, *, retry_at: datetime | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retry_at = retry_at

    def detail(self) -> dict[str, str]:
        detail = {"code": self.code, "message": self.message}
        if self.retry_at is not None:
            detail["retry_at"] = self.retry_at.isoformat()
        return detail


async def _active_subscription(conn: asyncpg.Connection, user_id: str) -> asyncpg.Record | None:
    return await conn.fetchrow(
        """
        select s.*, p.max_video_minutes, p.max_clips_per_video,
               p.max_concurrent_jobs, p.max_series_sources
          from subscriptions s
          join plan_definitions p on p.code = s.plan_code
         where s.user_id = $1 and s.status in ('trialing', 'active')
         order by s.current_period_end desc nulls last
         limit 1
        """,
        user_id,
    )


async def _trial_plan(conn: asyncpg.Connection, user_id: str) -> asyncpg.Record | None:
    """Trial limits for an account without a paid plan; refuses once its video is used."""
    trial = await trial_svc.trial_entitlement(conn, user_id)
    if trial is None and await trial_svc.grant_trial(conn, user_id) == "granted":
        # The signup trigger grants the trial; this repairs a grant that failed there.
        log.warning("job.trial_granted_late", user_id=user_id)
        trial = await trial_svc.trial_entitlement(conn, user_id)
    if trial is not None and trial["trial_used"]:
        raise JobError(
            "trial_used",
            "Your free video has been used. Choose a plan to keep creating clips.",
        )
    return trial


async def _concurrent_jobs(conn: asyncpg.Connection, user_id: str) -> int:
    row = await conn.fetchrow(
        """
        select count(*)::int as n
          from jobs
         where user_id = $1
           and status in ('queued', 'downloading', 'transcribing', 'analyzing', 'rendering')
        """,
        user_id,
    )
    return int(row["n"]) if row else 0


async def refuse_after_empty_videos(
    conn: asyncpg.Connection, user_id: str, *, sending: int = 1
) -> None:
    """A video that gives nothing is free, and still takes its turn from everyone else's."""
    row = await conn.fetchrow(
        """
        with stopped as (
          select finished_at, error_code = any($2::text[]) as empty,
                 coalesce(error_code, '') <> all($4::text[])
                   and exists (select 1 from credit_ledger l
                                where l.job_id = jobs.id and l.reason = 'job_debit') as analyzed
            from jobs
           where user_id = $1 and status = 'failed'
             and finished_at > now() - interval '24 hours')
        select greatest(
                 (select finished_at from stopped where empty
                   order by finished_at desc offset $3 limit 1),
                 (select finished_at from stopped where analyzed
                   order by finished_at desc offset $5 limit 1)
               ) + interval '24 hours' as stopped,
               (select queued_at from jobs
                 where user_id = $1 and queued_at > now() - interval '24 hours'
                 order by queued_at desc offset $6 limit 1) + interval '24 hours' as sent
        """,
        user_id,
        list(EMPTY_VIDEO_CODES),
        EMPTY_VIDEOS_PER_DAY - 1,
        list(AWAY_CODES),
        STOPPED_VIDEOS_PER_DAY - 1,
        SENT_VIDEOS_PER_DAY - sending,
    )
    if retry_at := row["stopped"]:
        raise JobError(
            "too_many_empty_videos",
            "Too many videos gave no clip in the last 24 hours. "
            f"You can send another one on {retry_at:%d %B at %H:%M} UTC.",
            retry_at=retry_at,
        )
    if retry_at := row["sent"]:
        raise JobError(
            "too_many_videos",
            f"{SENT_VIDEOS_PER_DAY} videos in the last 24 hours is the most one account may send. "
            f"You can send another one on {retry_at:%d %B at %H:%M} UTC.",
            retry_at=retry_at,
        )


async def refuse_when_the_day_of_trials_is_full(conn: asyncpg.Connection, user_id: str) -> None:
    """Trials share one machine and one model key with the customers who pay.

    A place comes back when the video failed because of us or led nowhere, or when its
    owner gave it up before its turn. A video deleted with its account keeps its place.
    """
    await conn.execute(TRIAL_PLACES_LOCK)
    per_day, retry_at = get_settings().trial_videos_per_day, None
    if per_day > 0:
        retry_at = await conn.fetchval(
            """
            select t.sent_at + interval '24 hours'
              from trial_videos t
              left join jobs j on j.id = t.job_id
             where t.sent_at > now() - interval '24 hours'
               and (j.id is null
                    or j.status not in ('failed', 'canceled')
                    or j.error_code = any($1::text[]))
             order by t.sent_at desc
            offset $2 limit 1
            """,
            list(EMPTY_VIDEO_CODES),
            per_day - 1,
        )
        retry_at = retry_at or await conn.fetchval(
            """
            with mine as (
              select substring(lower(email) from $2) as domain from auth.users
               where id = $1 and lower(split_part(email, '@', 2)) !~ $3
            ), others as (
              select max(t.sent_at) as sent_at
                from trial_videos t
                join jobs j on j.id = t.job_id
                join auth.users u on u.id = j.user_id
                join mine on mine.domain = substring(lower(u.email) from $2)
               where t.sent_at > now() - interval '24 hours' and u.id <> $1
                 and (j.status not in ('failed', 'canceled') or j.error_code = any($4::text[]))
               group by u.id)
            select sent_at + interval '24 hours' from others
             order by sent_at desc offset $5 limit 1
            """,
            user_id,
            BOUGHT,
            SHARED_MAIL,
            list(EMPTY_VIDEO_CODES),
            TRIALS_OF_ONE_DOMAIN - 1,
        )
        if retry_at is None:
            return
    log.warning("job.trials_full", per_day=per_day, retry_at=retry_at and retry_at.isoformat())
    opens = "are closed for now" if retry_at is None else (
        f"of the day are all taken. A place opens on {retry_at:%d %B at %H:%M} UTC"
    )
    raise JobError(
        "trials_full", f"Free trials {opens}. With a plan you can start now.", retry_at=retry_at
    )


async def campaign_for(
    conn: asyncpg.Connection,
    *,
    user_id: str,
    campaign_id: UUID | None,
    source_url: str,
    goal: str = "",
) -> UUID | str:
    """The campaign the owner chose, else the one of the video itself."""
    if campaign_id is None:
        return await campaigns_svc.of_video(
            conn, user_id=user_id, source_url=source_url, goal=goal
        )
    if await campaigns_svc.get_campaign(conn, user_id=user_id, campaign_id=campaign_id) is None:
        raise JobError("campaign_not_found", "Campaign not found or not owned by you.")
    return campaign_id


def _row_to_job_out(row: asyncpg.Record) -> JobOut:
    return JobOut(
        id=str(row["id"]),
        campaign_id=str(row["campaign_id"]) if row["campaign_id"] else None,
        series_id=str(row["series_id"]) if row["series_id"] else None,
        series_position=row["series_position"],
        source_url=row["source_url"],
        source_title=row["source_title"],
        source_channel=row["source_channel"],
        target_clip_count=row["target_clip_count"],
        look=row["look"],
        status=row["status"],
        current_step=row["current_step"],
        duration_seconds=row["duration_seconds"],
        credits_estimated=row["credits_estimated"],
        credits_charged=row["credits_charged"],
        error_code=row["error_code"],
        error_message=row["error_message"],
        failed_step=row["failed_step"],
        retry_count=int(row["retry_count"] or 0),
        queued_at=row["queued_at"],
        started_at=row["started_at"],
        finished_at=row["finished_at"],
    )


_JOB_COLUMNS = """
    id, user_id, campaign_id, series_id, series_position, source_url,
    source_title, source_channel, target_clip_count, look, status, current_step,
    duration_seconds, credits_estimated, credits_charged,
    error_code, error_message, failed_step, retry_count,
    queued_at, started_at, finished_at
"""


def address_of_video(url: str) -> str:
    """What the worker downloads. The link of a channel would have it open every video of the
    channel, and one of another site would wait for its turn to be refused."""
    address = video_links.plain(url)
    if address is None:
        raise JobError(
            "unsupported_source",
            "Use links to individual YouTube videos, not channels or playlists.",
        )
    return address


async def already_made(
    conn: asyncpg.Connection, user_id: str, source_url: str
) -> JobOut | None:
    """The last time this account asked for this video, when it gave clips or still may."""
    row = await conn.fetchrow(
        f"""
        select {_JOB_COLUMNS} from jobs
         where user_id = $1 and source_url = $2 and status <> 'canceled'
           and (status not in ('completed', 'failed')
                or exists (select 1 from clips c where c.job_id = jobs.id))
         order by queued_at desc limit 1
        """,
        user_id,
        source_url,
    )
    return _row_to_job_out(row) if row else None


async def create_job(
    conn: asyncpg.Connection,
    *,
    user_id: str,
    payload: JobCreate,
    goal: str = "",
    in_line: bool = False,
    once: bool = False,
) -> JobOut:
    """``in_line``: behind the video being made, this one waits instead of being refused.
    ``once``: a video this account already asked for is not made again."""
    source_url = address_of_video(str(payload.source_url))
    async with conn.transaction():
        # Match series creation so two submissions cannot both pass the queue limit.
        await conn.execute("select pg_advisory_xact_lock(hashtext($1))", user_id)
        if once and (made := await already_made(conn, user_id, source_url)):
            return made
        sub = await _active_subscription(conn, user_id)
        if sub is None:
            sub = await _trial_plan(conn, user_id)
        if sub is None:
            raise JobError(
                "no_active_subscription", "You need an active subscription to create a job."
            )

        if payload.target_clip_count > int(sub["max_clips_per_video"]):
            raise JobError(
                "clip_count_exceeded",
                f"Your plan allows up to {sub['max_clips_per_video']} clips per video.",
            )

        campaign_id = await campaign_for(
            conn,
            user_id=user_id,
            campaign_id=payload.campaign_id,
            source_url=source_url,
            goal=goal,
        )

        going = await _concurrent_jobs(conn, user_id)
        waits = going >= int(sub["max_concurrent_jobs"])
        if waits and not (in_line and sub["plan_code"] != "trial" and going <= IN_LINE):
            raise JobError(
                "concurrent_jobs_exceeded",
                "You already have a job running. Wait for it to finish before starting another.",
            )

        balance = await credits_svc.get_balance(conn, user_id)
        if balance <= (going if waits else 0):  # one clip for each of those before it
            raise JobError(
                "insufficient_credits", "You have no clips left for this billing period."
            )
        await refuse_after_empty_videos(conn, user_id)
        on_trial = sub["plan_code"] == "trial"
        if on_trial:
            await refuse_when_the_day_of_trials_is_full(conn, user_id)

        brief = await campaigns_svc.brief_for(
            conn, campaign_id=campaign_id, source_url=source_url, pasted=payload.posting_brief
        )
        # A series of one: the worker opens it when nothing of this account is being made.
        series_id = waits and await conn.fetchval(
            "insert into clip_series (user_id, campaign_id) values ($1, $2) returning id",
            user_id,
            campaign_id,
        )
        row = await conn.fetchrow(
            f"""
            insert into jobs
              (user_id, campaign_id, source_url, target_clip_count, look,
               status, current_step, credits_estimated, posting_brief, series_id,
               series_position)
            values ($1, $2, $3, $4, $5, 'queued', 'queued', $6, $7, $8, $9)
            returning {_JOB_COLUMNS}
            """,
            user_id,
            campaign_id,
            source_url,
            payload.target_clip_count,
            payload.look,
            # Announced now, reserved by the worker once the source is known to be usable.
            min(payload.target_clip_count, balance),
            brief,
            series_id or None,
            0 if waits else None,
        )
        if on_trial:
            await conn.execute("insert into trial_videos (job_id) values ($1)", row["id"])

    if waits:
        return _row_to_job_out(row)
    try:
        await asyncio.wait_for(
            queue_svc.enqueue_job(str(row["id"])), ENQUEUE_TIMEOUT_SECONDS
        )
    except Exception as exc:
        # The worker reads its queue in Postgres: Redis only wakes it up sooner. The push
        # may also have been delivered before its answer was lost, so read the row again.
        log.warning("job.enqueue_failed", job_id=str(row["id"]), error_type=type(exc).__name__)
        row = await conn.fetchrow(f"select {_JOB_COLUMNS} from jobs where id = $1", row["id"])
    return _row_to_job_out(row)


async def list_jobs(conn: asyncpg.Connection, user_id: str, limit: int = 50) -> list[JobOut]:
    rows = await conn.fetch(
        f"""
        select {_JOB_COLUMNS}
          from jobs
         where user_id = $1
         order by queued_at desc
         limit $2
        """,
        user_id,
        limit,
    )
    return [_row_to_job_out(r) for r in rows]


async def get_job(conn: asyncpg.Connection, user_id: str, job_id: str) -> JobOut | None:
    row = await conn.fetchrow(
        f"""
        select {_JOB_COLUMNS}
          from jobs
         where id = $1 and user_id = $2
        """,
        job_id,
        user_id,
    )
    if row is None:
        return None
    return _row_to_job_out(row)


async def videos_ahead(conn: asyncpg.Connection, job_id: str) -> int:
    """How many videos go before this one, in the order the worker follows.

    Those being made, then the sources of series, then single videos (paid accounts first,
    with the one trial an hour that has waited for two, those restarted too often last,
    oldest first).
    """
    ahead = await conn.fetchval(
        """
        with paying as (
          select user_id from subscriptions where status in ('trialing', 'active')
        ), old_trial as (
          select j.id from jobs j
           where j.status = 'queued' and j.series_id is null
             and j.queued_at < now() - interval '2 hours'
             and j.user_id not in (select user_id from paying)
             and not exists (
               select 1 from jobs made
                where made.started_at > now() - interval '1 hour'
                  and made.user_id not in (select user_id from paying))
           order by j.retry_count > 1, j.queued_at, j.id
           limit 1
        ), line as (
          select j.id,
                 row_number() over (
                   order by j.status = 'queued',
                            j.series_id is null,
                            j.series_id is null
                              and j.user_id not in (select user_id from paying)
                              and j.id not in (select id from old_trial),
                            j.series_id is null and j.retry_count > 1,
                            j.queued_at, j.series_position, j.id) - 1 as ahead
            from jobs j
           where j.status in
             ('queued', 'downloading', 'transcribing', 'analyzing', 'rendering')
        )
        select ahead from line where id = $1
        """,
        job_id,
    )
    return int(ahead or 0)


async def cancel_job(conn: asyncpg.Connection, user_id: str, job_id: str) -> JobOut | None:
    """Take a waiting video out of the queue; None when the worker already has it.

    A queued video holds the clips made before a restart, and nothing else: the worker
    reserves after the download. They stay with their owner, who has paid for them.
    """
    row = await conn.fetchrow(
        f"""
        update jobs j
           set status = (case when made.any_clip then 'completed' else 'canceled' end)::job_status,
               current_step = case when made.any_clip then 'completed' else 'canceled' end,
               error_code = case when made.any_clip then 'clips_missing' end,
               credits_charged = made.charged, finished_at = now(), updated_at = now()
          from (select exists (select 1 from clips where job_id = $1) as any_clip,
                       (select coalesce(-sum(delta), 0) from credit_ledger
                         where job_id = $1 and reason in ('job_debit', 'job_refund')) as charged
               ) made
         where j.id = $1 and j.user_id = $2 and j.status = 'queued'
        returning {_JOB_COLUMNS}
        """,
        job_id,
        user_id,
    )
    return _row_to_job_out(row) if row else None
