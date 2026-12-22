from __future__ import annotations

import asyncpg
import structlog

from ..schemas import JobCreate, JobOut
from . import campaigns as campaigns_svc
from . import credits as credits_svc
from . import queue as queue_svc
from . import trial as trial_svc

log = structlog.get_logger()


class JobError(Exception):
    """Domain error used to short-circuit job creation with a stable code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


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


def _row_to_job_out(row: asyncpg.Record) -> JobOut:
    return JobOut(
        id=str(row["id"]),
        campaign_id=str(row["campaign_id"]) if row["campaign_id"] else None,
        series_id=str(row["series_id"]) if row["series_id"] else None,
        series_position=row["series_position"],
        source_url=row["source_url"],
        target_clip_count=row["target_clip_count"],
        status=row["status"],
        current_step=row["current_step"],
        duration_seconds=row["duration_seconds"],
        credits_estimated=row["credits_estimated"],
        credits_charged=row["credits_charged"],
        error_code=row["error_code"],
        error_message=row["error_message"],
        failed_step=row["failed_step"],
        retry_count=int(row["retry_count"] or 0),
        transcription_cost_cents=row["transcription_cost_cents"],
        analysis_tokens=row["analysis_tokens"],
        vision_frames_count=row["vision_frames_count"],
        render_seconds=row["render_seconds"],
        storage_bytes=int(row["storage_bytes"]) if row["storage_bytes"] is not None else None,
        total_cost_estimate_cents=row["total_cost_estimate_cents"],
        queued_at=row["queued_at"],
        started_at=row["started_at"],
        finished_at=row["finished_at"],
    )


_JOB_COLUMNS = """
    id, user_id, campaign_id, series_id, series_position, source_url,
    target_clip_count, status, current_step,
    duration_seconds, credits_estimated, credits_charged,
    error_code, error_message, failed_step, retry_count,
    transcription_cost_cents, analysis_tokens, vision_frames_count,
    render_seconds, storage_bytes, total_cost_estimate_cents,
    queued_at, started_at, finished_at
"""


async def create_job(
    conn: asyncpg.Connection,
    *,
    user_id: str,
    payload: JobCreate,
) -> JobOut:
    # Display estimate only. The worker reserves the measured duration atomically;
    # no credits are debited merely by creating a queued job.
    estimated = 1

    async with conn.transaction():
        # Match series creation so two submissions cannot both pass the queue limit.
        await conn.execute("select pg_advisory_xact_lock(hashtext($1))", user_id)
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

        campaign = await campaigns_svc.get_campaign(
            conn, user_id=user_id, campaign_id=payload.campaign_id
        )
        if campaign is None:
            raise JobError("campaign_not_found", "Campaign not found or not owned by you.")

        if await _concurrent_jobs(conn, user_id) >= int(sub["max_concurrent_jobs"]):
            raise JobError(
                "concurrent_jobs_exceeded",
                "You already have a job running. Wait for it to finish before starting another.",
            )

        balance = await credits_svc.get_balance(conn, user_id)
        if balance <= 0:
            raise JobError(
                "insufficient_credits", "You have no credits left for this billing period."
            )

        row = await conn.fetchrow(
            f"""
            insert into jobs
              (user_id, campaign_id, source_url, target_clip_count,
               status, current_step, credits_estimated)
            values ($1, $2, $3, $4, 'queued', 'queued', $5)
            returning {_JOB_COLUMNS}
            """,
            user_id,
            payload.campaign_id,
            str(payload.source_url),
            payload.target_clip_count,
            estimated,
        )

    try:
        await queue_svc.enqueue_job(str(row["id"]))
    except Exception as exc:
        # A successful push with a lost response may already be owned by a worker.
        # Only a still-queued job can be failed here; it has no debit to refund.
        failed = await conn.fetchval(
            """update jobs set status = 'failed', error_code = 'queue_unavailable',
                   error_message = 'Job could not be queued. Please try again.',
                   failed_step = 'enqueue', credits_charged = 0,
                   finished_at = now(), updated_at = now()
               where id = $1 and status = 'queued' returning id""",
            row["id"],
        )
        if failed is not None:
            log.warning("job.enqueue_failed", job_id=str(row["id"]), error_type=type(exc).__name__)
            raise JobError(
                "queue_unavailable", "Job could not be queued. Please try again."
            ) from exc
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

    One is made at a time: the current one, then the sources of series, then single
    videos (paid accounts first, those restarted too often last, oldest first).
    """
    ahead = await conn.fetchval(
        """
        with line as (
          select j.id,
                 row_number() over (
                   order by j.status = 'queued',
                            j.series_id is null,
                            j.series_id is null and not exists (
                              select 1 from subscriptions s
                               where s.user_id = j.user_id
                                 and s.status in ('trialing', 'active')),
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

    A queued video holds no credit: they are reserved after the download and returned
    before a restart. Clips made before a restart stay with their owner.
    """
    row = await conn.fetchrow(
        f"""
        update jobs j
           set status = (case when made.any_clip then 'completed' else 'canceled' end)::job_status,
               current_step = case when made.any_clip then 'completed' else 'canceled' end,
               error_code = case when made.any_clip then 'clips_missing' end,
               credits_charged = 0, finished_at = now(), updated_at = now()
          from (select exists (select 1 from clips where job_id = $1) as any_clip) made
         where j.id = $1 and j.user_id = $2 and j.status = 'queued'
        returning {_JOB_COLUMNS}
        """,
        job_id,
        user_id,
    )
    return _row_to_job_out(row) if row else None
