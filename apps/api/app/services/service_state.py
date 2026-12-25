"""Are customers' videos being processed right now?

The worker publishes a short-lived status in Redis: no status means no worker. The
uptime check reads the summary through ``/health``, so somebody is warned while the
site itself still answers; a waiting customer is told when we are the ones stopped.
"""

from __future__ import annotations

import asyncio
import json
import time

import structlog

from ..db import get_pool
from .queue import get_redis

log = structlog.get_logger()

WORKER_STATUS_KEY = "clipfactory:worker:status"
CACHE_SECONDS = 10.0
LOOKUP_TIMEOUT_SECONDS = 3.0

# Endings explained by the video or the account. Any other code, including one added
# later, is a failure of ours.
CUSTOMER_CAUSES = (
    "invalid_url",
    "video_too_long",
    "video_not_finished",
    "download_failed",
    "no_speech",
    "no_clips_selected",
    "insufficient_credits",
    "no_active_subscription",
    "clip_count_exceeded",
    "campaign_not_found",
)

_summary: tuple[float, dict[str, str]] | None = None
_lock = asyncio.Lock()


async def worker_status() -> dict[str, str]:
    """``state``: ready, paused or silent. ``credit``: ok, low or unknown."""
    try:
        raw = await asyncio.wait_for(
            get_redis().get(WORKER_STATUS_KEY), LOOKUP_TIMEOUT_SECONDS
        )
        if raw is not None:
            published = json.loads(raw)
            if published["state"] not in ("ready", "paused"):
                raise ValueError("unknown worker state")
            return {"state": published["state"], "credit": str(published["credit"])}
    except Exception as exc:
        log.warning("service_state.worker_unknown", error_type=type(exc).__name__)
    return {"state": "silent", "credit": "unknown"}


async def _videos() -> str:
    """failing: one was lost by our fault. late: one has been waiting for an hour, and nothing
    has moved since. A long queue that moves is a good day, not an outage."""

    async def lookup() -> tuple[bool, bool]:
        async with get_pool().acquire() as conn:
            row = await conn.fetchrow(
                """select exists (
                              select 1 from jobs
                               where finished_at > now() - interval '45 minutes'
                                 and error_code is not null
                                 and error_code <> all($1::text[])) as failing,
                          exists (
                              select 1 from jobs
                               where status = 'queued'
                                 and queued_at < now() - interval '1 hour')
                          and not exists (
                              select 1 from jobs
                               where status <> 'canceled'
                                 and greatest(started_at, finished_at)
                                     > now() - interval '1 hour') as late""",
                list(CUSTOMER_CAUSES),
            )
            return row["failing"], row["late"]

    try:
        failing, late = await asyncio.wait_for(lookup(), LOOKUP_TIMEOUT_SECONDS)
    except Exception as exc:
        log.warning("service_state.videos_unknown", error_type=type(exc).__name__)
        return "unknown"
    return "failing" if failing else "late" if late else "ok"


def forget() -> None:
    global _summary
    _summary = None


async def summary() -> dict[str, str]:
    """What the uptime check reads. Computed once per burst: the route is public."""
    global _summary
    async with _lock:
        if _summary is not None and time.monotonic() - _summary[0] < CACHE_SECONDS:
            return _summary[1]
        worker, videos = await asyncio.gather(worker_status(), _videos())
        healthy = worker["state"] == "ready" and videos == "ok"
        answer = {
            "status": "ok" if healthy else "degraded",
            "worker": worker["state"],
            "videos": videos,
            "credit": worker["credit"],
        }
        _summary = (time.monotonic(), answer)
        return answer
