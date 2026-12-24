"""Atomic job ownership and ledger-backed clip reservation.

A credit is one clip delivered. A video holds what it may deliver from the moment its
source is known to be usable, and ends charged for what it delivered, however it ended.

Row locks work with transaction-mode connection poolers. A queue delivery can
claim only a queued job; every mutation carries the attempt's fencing token.

A running attempt holds a lease: its worker refreshes ``jobs.updated_at`` every
``LEASE_RENEWAL_SECONDS``. The local attempt journal ends an attempt interrupted
by a restart at once; the lease covers what the journal cannot, a journal that
did not survive. An attempt silent for ``ATTEMPT_LEASE_SECONDS`` has no worker
left: any worker may end it.

An attempt stopped by a failure of ours goes back to the queue, where the
customer has nothing to do, and only fails once its restarts run out. A clip
already rendered is never taken back, and stays paid: the next attempt makes the
missing ones.
"""

from __future__ import annotations

import math
from uuid import UUID, uuid4

import asyncpg

LEASE_RENEWAL_SECONDS = 30.0
ATTEMPT_LEASE_SECONDS = 300.0

# The video itself may be what stops the worker: never restart it forever.
MAX_RESTARTS = 2


class JobStateError(RuntimeError):
    def __init__(self, code: str, message: str, *, step: str = "job_state") -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.step = step


def video_too_long(max_minutes: int) -> JobStateError:
    """The page of the video reads the limit out of this sentence (apps/web/lib/job-failure.ts)."""
    return JobStateError(
        "video_too_long",
        f"Video exceeds the {max_minutes} minute plan limit.",
        step="check_plan_max",
    )


def video_not_finished() -> JobStateError:
    return JobStateError(
        "video_not_finished", "This video is live, or not out yet.", step="download"
    )


def source_minutes(duration: float, max_minutes: int) -> int:
    """Minutes started, on the length the customer reads: "30:00" often lasts 1800.04 s.

    Refuses a source over the plan's limit. The minutes only tell what it costs us.
    """
    if not math.isfinite(duration) or duration <= 0:
        raise JobStateError(
            "probe_failed", "Source duration must be finite and positive.", step="probe"
        )
    shown = math.floor(duration)
    if shown > max_minutes * 60:
        raise video_too_long(max_minutes)
    return max(1, math.ceil(shown / 60))


async def trial_plan_limits(conn: asyncpg.Connection, user_id: str) -> asyncpg.Record | None:
    """Free-trial limits of an account without a paid plan (view trial_entitlements).

    Admission (API) already refused a used trial; the job being processed is
    what uses it, so this lookup deliberately ignores ``trial_used``.
    """
    return await conn.fetchrow(
        """select max_video_minutes, max_clips_per_video
             from trial_entitlements where user_id = $1""",
        user_id,
    )


async def claim_job(
    conn: asyncpg.Connection, job_id: str, *, token: str | None = None,
) -> asyncpg.Record | None:
    """Skip duplicate, terminal and active deliveries before touching any files.

    A series source is first reserved in Postgres by ``claim_next_series_job``
    (status ``downloading``, step ``series_claimed``, no attempt token yet). That
    pre-claim is converted here into a fenced attempt exactly like a queued job;
    once the step moves on, the row can no longer be claimed a second time.
    """
    parsed_id = UUID(job_id)
    return await conn.fetchrow(
        """
        update jobs set status = 'downloading', current_step = 'validate_url',
               worker_id = $2, started_at = now(), finished_at = null,
               error_code = null, error_message = null, failed_step = null,
               updated_at = now()
         where id = $1
           and (status = 'queued'
                or (status = 'downloading' and current_step = 'series_claimed'))
        returning *
        """,
        parsed_id,
        token or str(uuid4()),
    )


async def _lock_attempt(conn: asyncpg.Connection, job_id: str, user_id: str, token: str) -> None:
    # All credit writers in the worker and API admissions lock user -> job.
    await conn.fetchrow("select user_id from profiles where user_id = $1 for update", user_id)
    row = await conn.fetchrow(
        """select id from jobs where id = $1 and user_id = $2 and worker_id = $3
           and status in ('downloading', 'transcribing', 'analyzing', 'rendering') for update""",
        job_id,
        user_id,
        token,
    )
    if row is None:
        raise JobStateError("job_ownership_lost", "This attempt no longer owns the active job.")


async def renew_lease(conn: asyncpg.Connection, *, job_id: str, token: str) -> bool:
    """Sign of life of a running attempt; False once it ended or changed hands."""
    renewed = await conn.fetchval(
        """update jobs set updated_at = now()
            where id = $1 and worker_id = $2
              and status in ('downloading', 'transcribing', 'analyzing', 'rendering')
            returning id""",
        job_id,
        token,
    )
    return renewed is not None


async def _reserved(conn: asyncpg.Connection, job_id: str, user_id: str) -> int:
    return -int(
        await conn.fetchval(
            """select coalesce(sum(delta), 0) from credit_ledger
           where job_id = $1 and user_id = $2 and reason in ('job_debit', 'job_refund')""",
            job_id,
            user_id,
        )
    )


async def _hold(
    conn: asyncpg.Connection, job_id: str, user_id: str, clips: int, *, note: str
) -> None:
    """Bring what the video holds to ``clips``, from what the ledger says it holds."""
    delta = await _reserved(conn, job_id, user_id) - clips
    if delta:
        await conn.execute(
            """insert into credit_ledger (user_id, delta, reason, job_id, note)
               values ($1, $2, $3::text::credit_reason, $4, $5)""",
            user_id,
            delta,
            "job_refund" if delta > 0 else "job_debit",
            job_id,
            note,
        )


async def reserve_clips(
    conn: asyncpg.Connection, *, job_id: str, user_id: str, token: str, asked: int
) -> int:
    """Reserve the clips this video may deliver, before any paid analysis.

    What was asked, or what the account has left when that is less. One clip stays for each
    other source of the same series that is still waiting. The video says how many it got.
    A restarted video that cannot add to its ready clips stops there: no analysis for nothing.
    """
    if isinstance(asked, bool) or not isinstance(asked, int) or asked < 1:
        raise ValueError("asked must be a positive integer")
    async with conn.transaction():
        await _lock_attempt(conn, job_id, user_id, token)
        held = await _reserved(conn, job_id, user_id)
        row = await conn.fetchrow(
            """select (select coalesce(sum(delta), 0) from credit_ledger
                        where user_id = $2) as balance,
                      (select count(*) from clips where job_id = $1) as ready,
                      (select count(*) from jobs waiting join jobs this on this.id = $1
                        where waiting.series_id = this.series_id
                          and waiting.id <> this.id
                          and waiting.status = 'queued') as waiting""",
            job_id,
            user_id,
        )
        available = int(row["balance"]) + held
        if held < 0:
            raise JobStateError("credit_ledger_mismatch", "Unexpected reservation for this job.")
        clips = min(asked, available - row["waiting"])
        if clips <= row["ready"]:
            raise JobStateError(
                "insufficient_credits",
                f"No clip left for this video: balance {row['balance']}, "
                f"{row['waiting']} more waiting in its series.",
                step="check_credits",
            )
        await _hold(conn, job_id, user_id, clips, note=f"reserve {clips} of {asked} clips asked")
        await conn.execute(
            "update jobs set credits_estimated = $2 where id = $1", job_id, clips
        )
    return clips


async def _settle(conn: asyncpg.Connection, job_id: str, user_id: str) -> int:
    """Charge what was delivered and give the rest back.

    One story is one row of clips, whatever the number of its versions.
    """
    delivered = int(await conn.fetchval("select count(*) from clips where job_id = $1", job_id))
    await _hold(conn, job_id, user_id, delivered, note=f"{delivered} clips delivered")
    return delivered


async def settle_clips(
    conn: asyncpg.Connection, *, job_id: str, user_id: str, token: str
) -> int:
    """Called inside the same transaction that publishes job completion."""
    if not conn.is_in_transaction():
        raise RuntimeError("finalization requires a transaction")
    await _lock_attempt(conn, job_id, user_id, token)
    return await _settle(conn, job_id, user_id)


async def _complete_with_ready_clips(
    conn: asyncpg.Connection, job_id: str, *, charged: int, error_code: str | None = None
) -> None:
    await conn.execute(
        """update jobs set status = 'completed', current_step = 'completed',
               credits_charged = $2, error_code = $3, finished_at = now(), updated_at = now()
           where id = $1""",
        job_id,
        charged,
        error_code,
    )


async def restart_job(
    conn: asyncpg.Connection,
    *,
    job_id: str,
    user_id: str,
    token: str,
    patience_seconds: float | None = None,
) -> bool:
    """Put the video back in the queue; False when it has to fail instead.

    With ``patience_seconds`` the failure cannot come from the video: only the time
    since it was sent counts, not the number of restarts.
    """
    async with conn.transaction():
        try:
            await _lock_attempt(conn, job_id, user_id, token)
        except JobStateError:
            return False
        job = await conn.fetchrow(
            """select credits_estimated, retry_count,
                      queued_at > now() - make_interval(secs => $2) as fresh,
                      (select count(*) from clips where job_id = jobs.id) as ready
                 from jobs where id = $1""",
            job_id,
            patience_seconds or 0.0,
        )
        if job["ready"] >= job["credits_estimated"]:
            # Stopped between the last clip and the end: everything is there.
            await _complete_with_ready_clips(
                conn, job_id, charged=await _settle(conn, job_id, user_id)
            )
            return True
        counted = patience_seconds is None
        if job["retry_count"] >= MAX_RESTARTS if counted else not job["fresh"]:
            return False
        await _settle(conn, job_id, user_id)
        await conn.execute(
            """update jobs set status = 'queued', current_step = 'restarting',
                   worker_id = null, started_at = null,
                   retry_count = retry_count + $2, updated_at = now()
               where id = $1""",
            job_id,
            int(counted),
        )
    return True


async def fail_job(
    conn: asyncpg.Connection,
    *,
    job_id: str,
    user_id: str,
    token: str,
    code: str,
    step: str,
    message: str,
) -> bool:
    """End the video for good. Clips already rendered stay, and only they are charged."""
    async with conn.transaction():
        try:
            await _lock_attempt(conn, job_id, user_id, token)
        except JobStateError:
            return False
        delivered = await _settle(conn, job_id, user_id)
        if delivered:
            await _complete_with_ready_clips(
                conn, job_id, charged=delivered, error_code="clips_missing"
            )
            return True
        await conn.execute(
            """update jobs set status = 'failed', error_code = $1, error_message = $2,
                   failed_step = $3, credits_charged = 0, finished_at = now(), updated_at = now()
               where id = $4 and worker_id = $5""",
            code,
            message[:500],
            step,
            job_id,
            token,
        )
    return True


async def restart_or_fail(
    conn: asyncpg.Connection,
    *,
    job_id: str,
    user_id: str,
    token: str,
    code: str,
    step: str,
    message: str,
    patience_seconds: float | None = None,
) -> bool:
    """End an attempt stopped by a failure of ours."""
    attempt = {"job_id": job_id, "user_id": user_id, "token": token}
    return await restart_job(
        conn, **attempt, patience_seconds=patience_seconds
    ) or await fail_job(conn, **attempt, code=code, step=step, message=message)


async def end_abandoned_attempts(
    pool: asyncpg.Pool, *, lease_seconds: float = ATTEMPT_LEASE_SECONDS
) -> list[str]:
    """Restart or fail attempts whose lease expired; returns their job ids.

    Without it such a video stays "in progress" forever: its credits are gone and
    the account cannot start another one. The lease is read again under the same
    locks as every credit write, so a renewal or another worker always wins.
    """
    ended: list[str] = []
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """select id, user_id, worker_id from jobs
                where status in ('downloading', 'transcribing', 'analyzing', 'rendering')
                  and worker_id is not null
                  and updated_at < now() - make_interval(secs => $1)
                order by updated_at""",
            lease_seconds,
        )
        for row in rows:
            async with conn.transaction():
                await conn.fetchrow(
                    "select user_id from profiles where user_id = $1 for update", row["user_id"]
                )
                expired = await conn.fetchval(
                    """select id from jobs
                        where id = $1 and worker_id = $2
                          and status in ('downloading', 'transcribing', 'analyzing', 'rendering')
                          and updated_at < now() - make_interval(secs => $3)
                        for update""",
                    row["id"],
                    row["worker_id"],
                    lease_seconds,
                )
                if expired is not None and await restart_or_fail(
                    conn,
                    job_id=str(row["id"]),
                    user_id=str(row["user_id"]),
                    token=row["worker_id"],
                    code="worker_interrupted",
                    step="interrupted",
                    message="The worker disappeared.",
                ):
                    ended.append(str(row["id"]))
    return ended
