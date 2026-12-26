"""The worker applies the free-trial limits to an account without a paid plan."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from app.main import NEXT_SINGLE_JOB_SQL
from app.pipeline import runner
from app.pipeline.job_state import trial_plan_limits

pytestmark = pytest.mark.asyncio


@pytest.fixture
def until_transcription(monkeypatch, tmp_path):
    """Runs the real runner up to the credit reservation; transcription stops it."""
    settings = runner.get_settings().model_copy(update={"worker_tmp_dir": str(tmp_path)})
    monkeypatch.setattr(runner, "get_settings", lambda: settings)
    monkeypatch.setattr(runner.analytics, "fire_and_forget", lambda coroutine: coroutine.close())
    monkeypatch.setattr(runner, "_provider_pair", lambda: (SimpleNamespace(name="offline"), None))
    monkeypatch.setattr(runner, "_validate_url", AsyncMock())

    async def download(url, workdir, *, max_minutes):
        path = Path(workdir) / "source.mp4"
        path.write_bytes(b"source fixture")
        return str(path)

    monkeypatch.setattr(runner, "yt_dlp_download", download)
    monkeypatch.setattr(runner, "fetch_page_info", AsyncMock(return_value={}))
    monkeypatch.setattr(runner, "fetch_audience_heatmap", AsyncMock(return_value=None))
    monkeypatch.setattr(runner, "transcribe", AsyncMock(side_effect=RuntimeError("stop here")))
    probe = AsyncMock()
    monkeypatch.setattr(runner, "probe_duration_seconds", probe)
    return probe


async def trial_job(pool, *, clips=1, email="trial.worker@tests.clipsfactory.app"):
    user_id = uuid4()
    async with pool.acquire() as conn:
        # The one setting of the free trial's size.
        await conn.execute(
            "update plan_definitions set credits_per_period = $1 where code = 'trial'", clips
        )
        await conn.execute(
            "insert into auth.users (id, email, email_confirmed_at) values ($1, $2, now())",
            user_id, email,
        )
        campaign_id = await conn.fetchval(
            "insert into campaigns (user_id, name) values ($1, 'Trial') returning id", user_id
        )
        job_id = await conn.fetchval(
            """insert into jobs (user_id, campaign_id, source_url, target_clip_count,
                                 credits_estimated)
               values ($1, $2, 'https://youtu.be/abcdefghijk', 3, 1) returning id""",
            user_id,
            campaign_id,
        )
    return user_id, str(job_id)


async def ledger(pool, user_id):
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "select delta, reason::text from credit_ledger where user_id = $1 order by id",
            user_id,
        )
    return [(row["delta"], row["reason"]) for row in rows]


async def test_trial_limits_come_from_the_trial_plan(db_pool, account):
    user_id, _ = await trial_job(db_pool)
    async with db_pool.acquire() as conn:
        limits = await trial_plan_limits(conn, str(user_id))
        assert dict(limits) == {"max_video_minutes": 15, "max_clips_per_video": 3}
        # A paying account (the shared fixture) has no trial row.
        assert await trial_plan_limits(conn, str(account[0])) is None


async def test_trial_source_over_fifteen_minutes_fails_before_any_debit(
    db_pool, until_transcription
):
    until_transcription.return_value = 15 * 60 + 30
    user_id, job_id = await trial_job(db_pool)
    await runner.run_job(db_pool, job_id)
    async with db_pool.acquire() as conn:
        job = await conn.fetchrow("select status::text, error_code from jobs where id = $1", job_id)
        assert dict(job) == {"status": "failed", "error_code": "video_too_long"}
        assert await conn.fetchval(
            "select trial_used from trial_entitlements where user_id = $1", user_id
        ) is False
    assert await ledger(db_pool, user_id) == [(1, "trial_grant")]


async def test_a_video_that_asks_more_clips_than_its_plan_gives_stops_before_any_debit(
    db_pool, until_transcription
):
    """Sent under a larger plan, its turn comes under a smaller one."""
    user_id, job_id = await trial_job(db_pool)
    async with db_pool.acquire() as conn:
        await conn.execute("update plan_definitions set max_clips_per_video = 2")
    await runner.run_job(db_pool, job_id)
    async with db_pool.acquire() as conn:
        job = await conn.fetchrow("select status::text, error_code from jobs where id = $1", job_id)
    assert dict(job) == {"status": "failed", "error_code": "clip_count_exceeded"}
    assert await ledger(db_pool, user_id) == [(1, "trial_grant")]


@pytest.mark.parametrize("clips", [1, 3])
async def test_trial_source_within_the_limit_reserves_the_trial_clips(
    db_pool, until_transcription, clips
):
    until_transcription.return_value = 14 * 60 + 1
    user_id, job_id = await trial_job(db_pool, clips=clips)
    await runner.run_job(db_pool, job_id)
    # Reserved whatever the length of the video, then refunded when the run stopped.
    assert await ledger(db_pool, user_id) == [
        (clips, "trial_grant"), (-clips, "job_debit"), (clips, "job_refund"),
    ]


async def paid_video(conn, *, sent_in: str):
    paying = uuid4()
    await conn.execute(
        """insert into auth.users (id, email, email_confirmed_at)
           values ($1, 'paid.worker@tests.clipsfactory.app', now())""",
        paying,
    )
    await conn.execute(
        "insert into subscriptions (user_id, plan_code, status) values ($1, 'starter', 'active')",
        paying,
    )
    return await conn.fetchval(
        """insert into jobs (user_id, source_url, target_clip_count, credits_estimated, queued_at)
           values ($1, 'https://youtu.be/abcdefghijk', 3, 1, now() + $2::text::interval)
           returning id""",
        paying, sent_in,
    )


async def test_a_paid_job_goes_before_older_trial_jobs(db_pool):
    """A burst of free trials never makes a customer wait behind it."""
    _, first_trial = await trial_job(db_pool)
    async with db_pool.acquire() as conn:
        paid_job = await paid_video(conn, sent_in="1 hour")
        assert await conn.fetchval(NEXT_SINGLE_JOB_SQL) == paid_job
        await conn.execute("update jobs set status = 'completed' where id = $1", paid_job)
        assert str(await conn.fetchval(NEXT_SINGLE_JOB_SQL)) == first_trial

        # A subscription that ended gives no priority: first come, first served again.
        await conn.execute("update jobs set status = 'queued' where id = $1", paid_job)
        await conn.execute("update subscriptions set status = 'canceled'")
        assert str(await conn.fetchval(NEXT_SINGLE_JOB_SQL)) == first_trial


async def test_a_trial_that_waited_two_hours_takes_its_turn(db_pool):
    """Customers cannot keep it waiting for ever, and it goes before nobody who came earlier."""
    _, trial = await trial_job(db_pool)
    async with db_pool.acquire() as conn:
        paid = await paid_video(conn, sent_in="0 minutes")
        for trial_waited, paid_waited, first in ((119, 1, paid), (121, 1, trial), (121, 122, paid)):
            await conn.executemany(
                "update jobs set queued_at = now() - $2 * interval '1 minute' where id = $1",
                [(trial, trial_waited), (paid, paid_waited)],
            )
            assert str(await conn.fetchval(NEXT_SINGLE_JOB_SQL)) == str(first)


async def test_trials_that_grew_old_together_go_before_customers_one_an_hour(db_pool):
    """Twenty-five trials of the morning must not all stand before who pays in the afternoon."""
    old = {(await trial_job(db_pool, email=f"old.{n}@tests.clipsfactory.app"))[1] for n in range(3)}
    async with db_pool.acquire() as conn:
        await conn.execute("update jobs set queued_at = now() - interval '3 hours'")
        paid = str(await paid_video(conn, sent_in="0 minutes"))

        async def goes_next():
            return str(await conn.fetchval(NEXT_SINGLE_JOB_SQL))

        async def made(job_id, *, minutes_ago):
            await conn.execute(
                """update jobs set status = 'completed',
                                   started_at = now() - $2 * interval '1 minute' where id = $1""",
                job_id, minutes_ago,
            )

        # The videos of customers do not use the trials' turn.
        await made(str(await paid_video(conn, sent_in="0 minutes")), minutes_ago=5)
        trial = await goes_next()
        assert trial in old
        for minutes_ago in (0, 59):
            await made(trial, minutes_ago=minutes_ago)
            assert await goes_next() == paid
        await made(trial, minutes_ago=61)
        assert await goes_next() in old - {trial}

        # Nobody who pays is waiting: the trials follow each other, whatever the hour.
        await made(trial, minutes_ago=5)
        await made(paid, minutes_ago=1)
        assert await goes_next() in old - {trial}
