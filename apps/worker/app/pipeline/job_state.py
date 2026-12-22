"""Atomic job ownership and ledger-backed credit reservation.

Row locks work with transaction-mode connection poolers. A queue delivery can
claim only a queued job; every mutation carries the attempt's fencing token.

A running attempt holds a lease: its worker refreshes ``jobs.updated_at`` every
``LEASE_RENEWAL_SECONDS``. The local attempt journal ends an attempt interrupted
by a restart at once; the lease covers what the journal cannot, a journal that
did not survive. An attempt silent for ``ATTEMPT_LEASE_SECONDS`` has no worker
left: any worker may end it and refund it.
"""

from __future__ import annotations

import math
from uuid import UUID, uuid4

import asyncpg

LEASE_RENEWAL_SECONDS = 30.0
ATTEMPT_LEASE_SECONDS = 300.0


class JobStateError(RuntimeError):
    def __init__(self, code: str, message: str, *, step: str = "job_state") -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.step = step


def billable_minutes(duration: float, max_minutes: int) -> int:
    if not math.isfinite(duration) or duration <= 0:
        raise JobStateError(
            "probe_failed", "Source duration must be finite and positive.", step="probe"
        )
    if duration > max_minutes * 60:
        raise JobStateError(
            "video_too_long",
            f"Video exceeds the {max_minutes} minute plan limit.",
            step="check_plan_max",
        )
    return max(1, math.ceil(duration / 60))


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


async def reserve_credits(
    conn: asyncpg.Connection,
    *,
    job_id: str,
    user_id: str,
    token: str,
    minutes: int,
) -> int:
    """Reserve the measured duration before paid analysis, exactly once."""
    if isinstance(minutes, bool) or not isinstance(minutes, int) or minutes < 1:
        raise ValueError("minutes must be a positive integer")
    async with conn.transaction():
        await _lock_attempt(conn, job_id, user_id, token)
        reserved = await _reserved(conn, job_id, user_id)
        if reserved < 0 or reserved > minutes:
            raise JobStateError("credit_ledger_mismatch", "Unexpected reservation for this job.")
        remaining = minutes - reserved
        if not remaining:
            return minutes
        balance = int(
            await conn.fetchval(
                "select coalesce(sum(delta), 0) from credit_ledger where user_id = $1",
                user_id,
            )
        )
        if balance < remaining:
            raise JobStateError(
                "insufficient_credits",
                f"Video needs {remaining} more credits; balance is {balance}.",
                step="check_credits",
            )
        await conn.execute(
            """insert into credit_ledger (user_id, delta, reason, job_id, note)
               values ($1, $2, 'job_debit', $3, 'reserve measured source duration')""",
            user_id,
            -remaining,
            job_id,
        )
    return minutes


async def confirm_reservation(
    conn: asyncpg.Connection,
    *,
    job_id: str,
    user_id: str,
    token: str,
    minutes: int,
) -> int:
    """Called inside the same transaction that publishes job completion."""
    if not conn.is_in_transaction():
        raise RuntimeError("finalization requires a transaction")
    await _lock_attempt(conn, job_id, user_id, token)
    if await _reserved(conn, job_id, user_id) != minutes:
        raise JobStateError("credit_ledger_mismatch", "Reserved credits changed before completion.")
    return minutes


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
    """Refund the actual net debit once; never create credits from an estimate."""
    async with conn.transaction():
        try:
            await _lock_attempt(conn, job_id, user_id, token)
        except JobStateError:
            return False
        refund = max(0, await _reserved(conn, job_id, user_id))
        if refund:
            await conn.execute(
                """insert into credit_ledger (user_id, delta, reason, job_id, note)
                   values ($1, $2, 'job_refund', $3, $4)""",
                user_id,
                refund,
                job_id,
                f"refund after {step}: {message[:200]}",
            )
        await conn.execute("delete from clips where job_id = $1 and user_id = $2", job_id, user_id)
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


async def fail_abandoned_attempts(
    pool: asyncpg.Pool, *, lease_seconds: float = ATTEMPT_LEASE_SECONDS
) -> list[str]:
    """End and refund attempts whose lease expired; returns their job ids.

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
                if expired is not None and await fail_job(
                    conn,
                    job_id=str(row["id"]),
                    user_id=str(row["user_id"]),
                    token=row["worker_id"],
                    code="worker_interrupted",
                    step="interrupted",
                    message="The worker disappeared. Reserved credits were refunded.",
                ):
                    ended.append(str(row["id"]))
    return ended
