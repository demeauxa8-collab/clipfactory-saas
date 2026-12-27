import asyncio
from uuid import uuid4

import asyncpg
import pytest
from app.attempt_journal import AttemptJournal
from app.pipeline.job_state import (
    JobStateError,
    claim_job,
    fail_job,
    renew_lease,
    reserve_clips,
    restart_job,
    settle_clips,
)
from app.pipeline.runner import _set_status, run_job

pytestmark = pytest.mark.asyncio


async def new_job(pool, account):
    async with pool.acquire() as conn:
        return str(
            await conn.fetchval(
                """insert into jobs (user_id, campaign_id, source_url, target_clip_count,
                   credits_estimated) values ($1, $2, 'https://youtu.be/test', 3, 1) returning id""",
                *account,
            )
        )


async def claim(pool, job_id):
    async with pool.acquire() as conn:
        return await claim_job(conn, job_id)


async def reserve(pool, job_id, user_id, token, asked=3):
    async with pool.acquire() as conn:
        return await reserve_clips(
            conn, job_id=job_id, user_id=str(user_id), token=token, asked=asked
        )


async def settle(pool, job_id, user_id, token):
    async with pool.acquire() as conn, conn.transaction():
        return await settle_clips(conn, job_id=job_id, user_id=str(user_id), token=token)


async def deliver(pool, job_id, user_id, *stories):
    async with pool.acquire() as conn:
        for idx in stories:
            await conn.execute(
                """insert into clips (job_id, user_id, idx, start_seconds, end_seconds, r2_key)
                   values ($1, $2, $3, 1, 20, 'clips/x.mp4')""",
                job_id, user_id, idx,
            )


async def leave(pool, user_id, clips):
    """The account has this many clips left (the shared fixture gives it ten)."""
    async with pool.acquire() as conn:
        await conn.execute(
            """insert into credit_ledger (user_id, delta, reason)
               values ($1, $2, 'manual_adjustment')""",
            user_id, clips - 10,
        )


async def job_lines(pool, job_id):
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "select delta from credit_ledger where job_id = $1 order by id", job_id
        )
    return [row["delta"] for row in rows]


async def planned(pool, job_id):
    async with pool.acquire() as conn:
        return await conn.fetchval("select credits_estimated from jobs where id = $1", job_id)


async def fail(pool, job_id, user_id, token):
    async with pool.acquire() as conn:
        return await fail_job(
            conn,
            job_id=job_id,
            user_id=str(user_id),
            token=token,
            code="test_failure",
            step="render",
            message="Injected failure",
        )


async def balance(pool, user_id):
    async with pool.acquire() as conn:
        return await conn.fetchval(
            "select sum(delta) from credit_ledger where user_id = $1", user_id
        )


async def test_simultaneous_deliveries_have_one_owner(db_pool, account):
    job_id = await new_job(db_pool, account)
    rows = await asyncio.gather(*(claim(db_pool, job_id) for _ in range(5)))
    assert sum(row is not None for row in rows) == 1
    assert await balance(db_pool, account[0]) == 10


async def test_refund_before_debit_and_duplicate_failure_never_mint_credits(
    db_pool, account
):
    job_id = await new_job(db_pool, account)
    row = await claim(db_pool, job_id)
    results = await asyncio.gather(
        *(fail(db_pool, job_id, account[0], row["worker_id"]) for _ in range(3))
    )
    assert results.count(True) == 1
    assert await balance(db_pool, account[0]) == 10
    async with db_pool.acquire() as conn:
        assert (
            await conn.fetchval(
                "select count(*) from credit_ledger where job_id = $1", job_id
            )
            == 0
        )


async def test_clips_are_reserved_once_and_refunded_once(db_pool, account):
    job_id = await new_job(db_pool, account)
    token = (await claim(db_pool, job_id))["worker_id"]
    held = await asyncio.gather(*(reserve(db_pool, job_id, account[0], token) for _ in range(3)))
    assert held == [3, 3, 3]
    assert await balance(db_pool, account[0]) == 7
    await asyncio.gather(*(fail(db_pool, job_id, account[0], token) for _ in range(3)))
    assert await balance(db_pool, account[0]) == 10
    assert await job_lines(db_pool, job_id) == [-3, 3]


@pytest.mark.parametrize(("left", "gets"), [(12, 3), (3, 3), (2, 2), (1, 1)])
async def test_a_video_gets_what_the_account_has_left_and_says_so(db_pool, account, left, gets):
    await leave(db_pool, account[0], left)
    job_id = await new_job(db_pool, account)
    token = (await claim(db_pool, job_id))["worker_id"]
    assert await reserve(db_pool, job_id, account[0], token) == gets
    assert await planned(db_pool, job_id) == gets
    assert await balance(db_pool, account[0]) == left - gets


@pytest.mark.parametrize("left", [0, -2])
async def test_an_account_without_a_clip_left_reserves_nothing(db_pool, account, left):
    await leave(db_pool, account[0], left)
    job_id = await new_job(db_pool, account)
    token = (await claim(db_pool, job_id))["worker_id"]
    with pytest.raises(JobStateError) as refused:
        await reserve(db_pool, job_id, account[0], token)
    assert refused.value.code == "insufficient_credits"
    assert await balance(db_pool, account[0]) == left
    assert await job_lines(db_pool, job_id) == []


async def test_concurrent_videos_cannot_overdraw_one_balance(db_pool, account):
    await leave(db_pool, account[0], 4)
    jobs = [await new_job(db_pool, account) for _ in range(3)]
    rows = [await claim(db_pool, job_id) for job_id in jobs]
    results = await asyncio.gather(
        *(
            reserve(db_pool, job_id, account[0], row["worker_id"])
            for job_id, row in zip(jobs, rows, strict=True)
        ),
        return_exceptions=True,
    )
    assert sorted(value for value in results if isinstance(value, int)) == [1, 3]
    assert sum(isinstance(value, JobStateError) for value in results) == 1
    assert await balance(db_pool, account[0]) == 0


@pytest.mark.parametrize("delivered", [0, 1, 2, 3])
async def test_only_delivered_clips_are_charged(db_pool, account, delivered):
    job_id = await new_job(db_pool, account)
    token = (await claim(db_pool, job_id))["worker_id"]
    await reserve(db_pool, job_id, account[0], token)
    await deliver(db_pool, job_id, account[0], *range(delivered))
    assert await settle(db_pool, job_id, account[0], token) == delivered
    # Settled twice, charged once.
    assert await settle(db_pool, job_id, account[0], token) == delivered
    assert await balance(db_pool, account[0]) == 10 - delivered


async def test_a_restarted_video_still_gets_all_it_asked(db_pool, account):
    """The clip it made is paid: its share is that clip and what the account has left."""
    await leave(db_pool, account[0], 3)
    job_id = await new_job(db_pool, account)
    token = (await claim(db_pool, job_id))["worker_id"]
    assert await reserve(db_pool, job_id, account[0], token) == 3
    await deliver(db_pool, job_id, account[0], 0)
    async with db_pool.acquire() as conn:
        assert await restart_job(conn, job_id=job_id, user_id=str(account[0]), token=token)
    assert await balance(db_pool, account[0]) == 2
    token = (await claim(db_pool, job_id))["worker_id"]
    assert await reserve(db_pool, job_id, account[0], token) == 3
    assert await balance(db_pool, account[0]) == 0


async def test_clips_offered_for_a_video_are_not_taken_back_by_its_end(db_pool, account):
    """Written by hand while it runs, with its id: they are not part of what it holds."""
    job_id = await new_job(db_pool, account)
    token = (await claim(db_pool, job_id))["worker_id"]
    await reserve(db_pool, job_id, account[0], token)
    async with db_pool.acquire() as conn:
        await conn.execute(
            """insert into credit_ledger (user_id, delta, reason, job_id)
               values ($1, 2, 'manual_adjustment', $2)""",
            account[0], job_id,
        )
    await deliver(db_pool, job_id, account[0], 0)
    assert await settle(db_pool, job_id, account[0], token) == 1
    assert await balance(db_pool, account[0]) == 10 + 2 - 1


async def test_a_video_is_charged_only_with_the_transaction_that_ends_it(db_pool, account):
    """Alone, the charge would stay when the end of the video is not written."""
    job_id = await new_job(db_pool, account)
    token = (await claim(db_pool, job_id))["worker_id"]
    async with db_pool.acquire() as conn:
        with pytest.raises(RuntimeError, match="transaction"):
            await settle_clips(conn, job_id=job_id, user_id=str(account[0]), token=token)


async def test_one_story_is_one_clip_whatever_its_versions(db_pool, account):
    """A row of clips is what the customer pays: a second version cannot be another one."""
    job_id = await new_job(db_pool, account)
    await deliver(db_pool, job_id, account[0], 0)
    with pytest.raises(asyncpg.UniqueViolationError):
        await deliver(db_pool, job_id, account[0], 0)


async def test_stale_attempt_cannot_write_or_refund(db_pool, account):
    job_id = await new_job(db_pool, account)
    token = (await claim(db_pool, job_id))["worker_id"]
    await reserve(db_pool, job_id, account[0], token)
    assert not await fail(db_pool, job_id, account[0], str(uuid4()))
    with pytest.raises(JobStateError):
        await settle(db_pool, job_id, account[0], str(uuid4()))
    async with db_pool.acquire() as conn:
        with pytest.raises(JobStateError):
            await _set_status(conn, job_id, "rendering", token="old_attempt")
        # Nor keep alive a video that another worker holds.
        assert not await renew_lease(conn, job_id=job_id, token="old_attempt")
        assert await renew_lease(conn, job_id=job_id, token=token)
    assert await balance(db_pool, account[0]) == 7


async def test_terminal_job_is_not_rerun_or_refunded(db_pool, account):
    job_id = await new_job(db_pool, account)
    token = (await claim(db_pool, job_id))["worker_id"]
    await reserve(db_pool, job_id, account[0], token)
    await deliver(db_pool, job_id, account[0], 0, 1)
    assert await settle(db_pool, job_id, account[0], token) == 2
    async with db_pool.acquire() as conn:
        await conn.execute("update jobs set status = 'completed' where id = $1", job_id)
    await run_job(db_pool, job_id)
    assert not await fail(db_pool, job_id, account[0], token)
    assert await balance(db_pool, account[0]) == 8


@pytest.mark.parametrize("completed", [False, True])
async def test_restart_recovers_only_interrupted_owned_attempt(
    db_pool, account, tmp_path, completed
):
    job_id = await new_job(db_pool, account)
    token = str(uuid4())
    with AttemptJournal(str(tmp_path / "state"), str(tmp_path / "work")) as journal:
        journal.start(job_id, token)
        async with db_pool.acquire() as conn:
            await claim_job(conn, job_id, token=token)
        await reserve(db_pool, job_id, account[0], token)
        if completed:
            async with db_pool.acquire() as conn:
                await conn.execute("update jobs set status = 'completed' where id = $1", job_id)
    with AttemptJournal(str(tmp_path / "state"), str(tmp_path / "work")) as journal:
        assert await journal.recover(db_pool)
        assert not await journal.recover(db_pool)
    assert await balance(db_pool, account[0]) == (7 if completed else 10)
    async with db_pool.acquire() as conn:
        row = await conn.fetchrow("select status, worker_id from jobs where id = $1", job_id)
        assert row["status"] == ("completed" if completed else "queued")
        assert row["worker_id"] == (token if completed else None)
        refunds = await conn.fetchval(
            "select count(*) from credit_ledger where job_id = $1 and reason = 'job_refund'", job_id
        )
        assert refunds == (0 if completed else 1)
