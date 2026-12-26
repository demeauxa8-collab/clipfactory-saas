"""Series claims (Postgres, SKIP LOCKED) feed the same fenced attempt model."""

import asyncio

import pytest
from app.pipeline import runner
from app.pipeline.job_state import (
    JobStateError,
    claim_job,
    fail_job,
    reserve_clips,
    settle_clips,
)
from app.series_queue import claim_next_series_job

pytestmark = pytest.mark.asyncio


async def new_series(pool, account, count):
    user_id, campaign_id = account
    async with pool.acquire() as conn:
        series_id = await conn.fetchval(
            "insert into clip_series (user_id, campaign_id) values ($1, $2) returning id",
            user_id,
            campaign_id,
        )
        ids = []
        for position in range(count):
            ids.append(
                str(
                    await conn.fetchval(
                        """insert into jobs (user_id, campaign_id, source_url,
                           target_clip_count, credits_estimated, series_id, series_position)
                           values ($1, $2, $3, 3, 1, $4, $5) returning id""",
                        user_id,
                        campaign_id,
                        f"https://youtu.be/source{position:05}",
                        series_id,
                        position,
                    )
                )
            )
    return ids


async def balance(pool, user_id):
    async with pool.acquire() as conn:
        return await conn.fetchval(
            "select sum(delta) from credit_ledger where user_id = $1", user_id
        )


async def test_series_preclaim_becomes_one_fenced_attempt_in_order(db_pool, account):
    user_id = account[0]
    first, second = await new_series(db_pool, account, 2)

    assert await claim_next_series_job(db_pool) == first
    # The next source waits for the first one to reach a terminal state.
    assert await claim_next_series_job(db_pool) is None

    async def claim():
        async with db_pool.acquire() as conn:
            return await claim_job(conn, first)

    rows = await asyncio.gather(*(claim() for _ in range(4)))
    owners = [row for row in rows if row is not None]
    assert len(owners) == 1
    token = owners[0]["worker_id"]

    async with db_pool.acquire() as conn:
        assert await reserve_clips(
            conn, job_id=first, user_id=str(user_id), token=token, asked=3
        ) == 3
    assert await balance(db_pool, user_id) == 7

    async with db_pool.acquire() as conn:
        assert await fail_job(
            conn,
            job_id=first,
            user_id=str(user_id),
            token=token,
            code="render_qc_failed",
            step="render_qc",
            message="Injected failure",
        )
        # A second failure report for the same attempt is a no-op.
        assert not await fail_job(
            conn,
            job_id=first,
            user_id=str(user_id),
            token=token,
            code="render_qc_failed",
            step="render_qc",
            message="Injected failure",
        )
    assert await balance(db_pool, user_id) == 10

    # A failed source does not block the rest of the series.
    assert await claim_next_series_job(db_pool) == second


async def test_a_source_whose_worker_died_before_it_began_is_taken_again(db_pool, account):
    """Set aside for a worker that never claimed it: it has no attempt whose lease can expire."""
    [source] = await new_series(db_pool, account, 1)
    assert await claim_next_series_job(db_pool) == source
    assert await claim_next_series_job(db_pool) is None
    async with db_pool.acquire() as conn:
        await conn.execute(
            "update jobs set started_at = now() - interval '121 seconds' where id = $1", source
        )
    assert await claim_next_series_job(db_pool) == source


async def test_two_workers_that_look_together_take_one_source_of_a_series(db_pool, account):
    """The other one is taking the first source: the second still waits for it to end."""
    first, _ = await new_series(db_pool, account, 2)
    async with db_pool.acquire() as other, other.transaction():
        await other.execute("select 1 from jobs where id = $1 for update", first)
        assert await claim_next_series_job(db_pool) is None
    assert await claim_next_series_job(db_pool) == first


async def test_a_series_waits_for_the_other_video_of_its_account(db_pool, account):
    """An account has one video made at a time, whatever the number of workers."""
    [source] = await new_series(db_pool, account, 1)
    async with db_pool.acquire() as conn:
        other = await conn.fetchval(
            """insert into jobs (user_id, campaign_id, source_url, target_clip_count,
                                 credits_estimated, status)
               values ($1, $2, 'https://youtu.be/alone', 3, 1, 'rendering') returning id""",
            *account,
        )
        assert await claim_next_series_job(db_pool) is None
        await conn.execute("update jobs set status = 'completed' where id = $1", other)
    assert await claim_next_series_job(db_pool) == source


@pytest.mark.parametrize(
    ("left", "delivered", "reserved"),
    [
        # Three videos that ask for 3 clips each: one stays for every video that waits.
        pytest.param(4, [2, 1, 1], [2, 1, 1], id="everything delivered"),
        pytest.param(4, [0, 3, 1], [2, 3, 1], id="nothing in the first"),
        pytest.param(4, [1, 0, 3], [2, 2, 3], id="less than reserved, then nothing"),
        # Part of the month was refunded after they were sent.
        pytest.param(2, [0, 1, 1], [0, 1, 1], id="fewer clips than videos"),
    ],
)
async def test_a_short_series_leaves_a_clip_to_every_source_still_waiting(
    db_pool, account, left, delivered, reserved
):
    user_id = account[0]
    async with db_pool.acquire() as conn:
        await conn.execute(
            """insert into credit_ledger (user_id, delta, reason)
               values ($1, $2, 'manual_adjustment')""",
            user_id, left - 10,
        )
    held = []
    for job_id, made in zip(await new_series(db_pool, account, 3), delivered, strict=True):
        assert await claim_next_series_job(db_pool) == job_id
        async with db_pool.acquire() as conn:
            token = (await claim_job(conn, job_id))["worker_id"]
            attempt = {"job_id": job_id, "user_id": str(user_id), "token": token}
            try:
                held.append(await reserve_clips(conn, **attempt, asked=3))
            except JobStateError as refused:
                assert refused.code == "insufficient_credits"
                held.append(0)
                await fail_job(
                    conn, **attempt, code=refused.code, step=refused.step, message=str(refused)
                )
                continue
            for idx in range(made):
                await conn.execute(
                    """insert into clips (job_id, user_id, idx, start_seconds, end_seconds, r2_key)
                       values ($1, $2, $3, 1, 20, 'clips/x.mp4')""",
                    job_id, user_id, idx,
                )
            async with conn.transaction():
                await settle_clips(conn, **attempt)
                await conn.execute("update jobs set status = 'completed' where id = $1", job_id)
    assert held == reserved
    assert await balance(db_pool, user_id) == left - sum(delivered)


@pytest.mark.parametrize("plan", ["canceled", "past_due"])
async def test_the_end_of_the_plan_ends_the_videos_still_waiting(
    db_pool, account, monkeypatch, tmp_path, plan
):
    """Each gets the answer of a single video, and none stays "next in a few seconds" for good."""
    settings = runner.get_settings().model_copy(update={"worker_tmp_dir": str(tmp_path)})
    monkeypatch.setattr(runner, "get_settings", lambda: settings)
    monkeypatch.setattr(runner.analytics, "fire_and_forget", lambda coroutine: coroutine.close())
    first, *waiting = await new_series(db_pool, account, 3)
    async with db_pool.acquire() as conn:
        await conn.execute("update jobs set status = 'completed' where id = $1", first)
        await conn.execute("update subscriptions set status = $1", plan)
    for job_id in waiting:
        assert await claim_next_series_job(db_pool) == job_id
        assert await runner.run_job(db_pool, job_id) == "no_active_subscription"
    assert await claim_next_series_job(db_pool) is None
    assert await balance(db_pool, account[0]) == 10
