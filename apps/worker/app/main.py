from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
from contextlib import suppress
from uuid import UUID

import redis.asyncio as redis_async
import structlog

from .analytics import keep_forgetting
from .attempt_journal import AttemptJournal
from .db import close_pool, get_pool, init_pool
from .letters import keep_posting
from .log_sanitize import scrub_email_values
from .pipeline.corrections import keep_correcting
from .pipeline.job_state import end_abandoned_attempts
from .pipeline.runner import run_job
from .pipeline.v4.asking import let_go
from .pipeline.v4.ready import require_tools
from .prospecting.desk import keep_writing
from .providers.openrouter import OpenRouterProvider
from .series_queue import claim_next_series_job
from .settings import get_settings
from .side_by_side import SLOT, keep_side_by_side, stop_when_alone
from .worker_status import PAUSED_TURN_SECONDS, WorkerStatus

log = structlog.get_logger()

JOBS_QUEUE_KEY = "clipfactory:jobs:queue"
# A Redis that takes the connection and never answers must not hold the videos waiting in
# Postgres.
REDIS_TIMEOUT_SECONDS = 5.0

# Customers with a paid plan first: a burst of free trials must not make them wait. A
# trial that has waited two hours goes before them, or a busy day could keep it waiting for
# ever, but only one in an hour: those sent together grow old together.
# Then first come, first served, except a video already restarted twice: it may be
# what stops the worker, so the others go first. The API counts places in this order
# (videos_ahead).
NEXT_SINGLE_JOB_SQL = """
    with paying as (
      select user_id from subscriptions where status in ('trialing', 'active')
    )
    select j.id from jobs j
     where j.status = 'queued' and j.series_id is null
     order by (j.user_id in (select user_id from paying) or (
         j.queued_at < now() - interval '2 hours' and not exists (
           select 1 from jobs made
            where made.started_at > now() - interval '1 hour'
              and made.user_id not in (select user_id from paying))
       )) desc, j.retry_count > 1, j.queued_at, j.id
     limit 1
"""


def _configure_logging(level: str) -> None:
    logging.basicConfig(level=level.upper())
    structlog.configure(
        processors=[
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.add_log_level,
            scrub_email_values,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(getattr(logging, level.upper())),
    )


async def _run_until_stop(
    pool, job_id: str, stop_event: asyncio.Event, journal=None
) -> str | None:
    """The error code the video ended with, None when it was delivered."""
    job = asyncio.create_task(
        run_job(pool, job_id) if journal is None else run_job(pool, job_id, attempt_journal=journal)
    )
    stopping = asyncio.create_task(stop_event.wait())
    try:
        done, _ = await asyncio.wait({job, stopping}, return_when=asyncio.FIRST_COMPLETED)
        if job in done:
            return await job
        job.cancel()
        with suppress(asyncio.CancelledError):
            await job
        return None
    finally:
        # Cancellation must reach the pipeline's refund handler and its child
        # process cleanup before connections are closed.
        for task in (job, stopping):
            if not task.done():
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task


async def _worker_loop(
    stop_event: asyncio.Event, journal: AttemptJournal, *, slot: int = 0
) -> None:
    """One video at a time. ``slot``: which one this worker is, beside others; 0 when alone."""
    settings = get_settings()
    pool = get_pool()
    client = redis_async.from_url(
        settings.redis_url,
        decode_responses=True,
        socket_connect_timeout=REDIS_TIMEOUT_SECONDS,
        socket_timeout=settings.worker_poll_interval + REDIS_TIMEOUT_SECONDS,
    )
    status = WorkerStatus(client, pool, slot=slot)

    async def run(job_id: str) -> None:
        with status.working():
            outcome = await _run_until_stop(pool, job_id, stop_event, journal)
        await status.finished(outcome)

    log.info("worker.ready", slot=slot)
    try:
        await status.start()
        while not stop_event.is_set():
            try:
                if await journal.recover(pool):
                    log.info("worker.attempt_journal.resolved")
                for abandoned_id in await end_abandoned_attempts(pool):
                    log.warning("worker.attempt_abandoned", job_id=abandoned_id)
            except Exception as exc:
                log.warning("worker.attempt_recovery.error", error_type=type(exc).__name__)
                await asyncio.sleep(2)
                continue
            if not await status.turn():
                await asyncio.sleep(PAUSED_TURN_SECONDS)
                continue
            # Series sources are ordered and claimed in Postgres (SKIP LOCKED),
            # ahead of the Redis queue for ordinary single-source jobs.
            try:
                series_job_id = await claim_next_series_job(pool)
            except Exception as exc:
                log.warning("worker.series_claim.error", error_type=type(exc).__name__)
                series_job_id = None
            if series_job_id:
                try:
                    await run(series_job_id)
                except Exception as exc:
                    log.exception("worker.run_job.crash", job_id=series_job_id, err=str(exc))
                continue

            # Postgres is authoritative. Redis is a wake-up hint, so a lost BLPOP
            # delivery or a Redis outage cannot strand a queued single-source job.
            try:
                async with pool.acquire() as conn:
                    queued_id = await conn.fetchval(NEXT_SINGLE_JOB_SQL)
                if queued_id is not None:
                    await run(str(queued_id))
                    continue
            except Exception as exc:
                log.warning("worker.queued_job.error", error_type=type(exc).__name__)
                await asyncio.sleep(2)
                continue

            try:
                result = await client.blpop(JOBS_QUEUE_KEY, timeout=settings.worker_poll_interval)
            except Exception as exc:
                log.warning("worker.queue.error", err=str(exc))
                await asyncio.sleep(2)
                continue
            if result is None:
                continue
            _, raw = result
            if stop_event.is_set():
                await client.lpush(JOBS_QUEUE_KEY, raw)
                break
            try:
                payload = json.loads(raw)
                if not isinstance(payload, dict) or not isinstance(payload.get("job_id"), str):
                    raise ValueError("expected a job_id string")
                job_id = str(UUID(payload["job_id"]))
            except (ValueError, KeyError, TypeError) as exc:
                log.warning("worker.bad_payload", error_type=type(exc).__name__)
                continue
            try:
                await run(job_id)
            except Exception as exc:
                log.exception("worker.run_job.crash", job_id=job_id, err=str(exc))
    finally:
        await status.stop()
        await client.aclose()


async def main() -> None:
    settings = get_settings()
    _configure_logging(settings.log_level)
    stop_event = asyncio.Event()

    def _handle_signal(*_args: object) -> None:
        log.info("worker.signal", action="stopping")
        stop_event.set()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _handle_signal)
        except NotImplementedError:
            pass

    if settings.selection_method == "v4":
        await require_tools(settings)
    slot = int(os.environ.get(SLOT, 0))
    if settings.worker_concurrency > 1 and not slot:
        await keep_side_by_side(settings.worker_concurrency, stop_event)
        return
    state_dir = settings.worker_state_dir or os.path.join(settings.worker_tmp_dir, ".state")
    if slot > 1:  # the first one keeps the folder of a worker alone, and what was cut there
        state_dir = os.path.join(state_dir, f"worker-{slot}")
    alone = asyncio.create_task(stop_when_alone(stop_event)) if slot else None
    letters: asyncio.Task[None] | None = None
    desk: asyncio.Task[None] | None = None
    corrections: asyncio.Task[None] | None = None
    forgetting: asyncio.Task[None] | None = None
    with AttemptJournal(state_dir, settings.worker_tmp_dir) as journal:
        try:
            await init_pool()
            # One desk and one pen are enough, however many videos are made side by side.
            if settings.writes_letters and slot <= 1:
                letters = asyncio.create_task(keep_posting(get_pool(), settings, stop_event))
            if settings.prospects_for and slot <= 1:
                desk = asyncio.create_task(
                    keep_writing(get_pool(), OpenRouterProvider(), settings, stop_event)
                )
            if settings.corrections_for and slot <= 1:
                corrections = asyncio.create_task(keep_correcting(get_pool(), stop_event))
            if settings.visits_kept_days > 0 and slot <= 1:
                forgetting = asyncio.create_task(
                    keep_forgetting(get_pool(), settings.visits_kept_days, stop_event)
                )
            await _worker_loop(stop_event, journal, slot=slot)
        finally:
            if letters is not None:
                letters.cancel()
                with suppress(asyncio.CancelledError):
                    await letters
            if desk is not None:
                await let_go(desk)
            if corrections is not None:
                corrections.cancel()
                with suppress(asyncio.CancelledError):
                    await corrections
            if forgetting is not None:
                forgetting.cancel()
                with suppress(asyncio.CancelledError):
                    await forgetting
            if alone is not None:
                alone.cancel()
            await close_pool()


if __name__ == "__main__":
    asyncio.run(main())
