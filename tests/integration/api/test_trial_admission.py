"""Job admission for trial accounts, on the migrated schema (queue mocked)."""

from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
import pytest_asyncio
from app.schemas import JobCreate, SeriesCreate
from app.services import jobs
from app.services.series import create_series

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def queue(monkeypatch):
    enqueue = AsyncMock()
    monkeypatch.setattr(jobs.queue_svc, "enqueue_job", enqueue)
    return enqueue


async def new_account(pool, email: str, *, confirm: bool = True):
    """A signup; confirm=True is the magic link clicked (the trial follows)."""
    user_id = uuid4()
    async with pool.acquire() as conn:
        await conn.execute("insert into auth.users (id, email) values ($1, $2)", user_id, email)
        if confirm:
            await conn.execute(
                "update auth.users set email_confirmed_at = now() where id = $1", user_id
            )
        campaign_id = await conn.fetchval(
            "insert into campaigns (user_id, name) values ($1, 'Trial campaign') returning id",
            user_id,
        )
    return str(user_id), str(campaign_id)


@pytest_asyncio.fixture
async def trial_account(db_pool):
    return await new_account(db_pool, "newcomer@tests.clipsfactory.app")


async def submit(pool, account, url="https://youtu.be/abcdefghijk"):
    user_id, campaign_id = account
    async with pool.acquire() as conn:
        return await jobs.create_job(
            conn,
            user_id=user_id,
            payload=JobCreate(campaign_id=campaign_id, source_url=url, target_clip_count=3),
        )


async def test_trial_account_runs_one_video_then_is_refused(db_pool, trial_account, queue):
    first = await submit(db_pool, trial_account)
    assert first.status == "queued"
    queue.assert_awaited_once_with(first.id)

    with pytest.raises(jobs.JobError) as refused:
        await submit(db_pool, trial_account, "https://youtu.be/bcdefghijkl")
    assert refused.value.code == "trial_used"

    # Still refused once that video is delivered.
    async with db_pool.acquire() as conn:
        await conn.execute("update jobs set status = 'completed' where id = $1", first.id)
    with pytest.raises(jobs.JobError) as refused:
        await submit(db_pool, trial_account, "https://youtu.be/bcdefghijkl")
    assert refused.value.code == "trial_used"


async def test_a_failed_trial_attempt_can_be_retried(db_pool, trial_account):
    first = await submit(db_pool, trial_account)
    async with db_pool.acquire() as conn:
        await conn.execute(
            "update jobs set status = 'failed', error_code = 'video_too_long' where id = $1",
            first.id,
        )
    retry = await submit(db_pool, trial_account, "https://youtu.be/bcdefghijkl")
    assert retry.status == "queued"


async def test_trial_accounts_cannot_start_a_series(db_pool, trial_account):
    user_id, campaign_id = trial_account
    payload = SeriesCreate(
        campaign_id=campaign_id,
        source_urls=["https://youtu.be/source00001", "https://youtu.be/source00002"],
    )
    async with db_pool.acquire() as conn:
        with pytest.raises(jobs.JobError) as refused:
            await create_series(conn, user_id=user_id, payload=payload)
        assert refused.value.code == "no_active_subscription"
        assert await conn.fetchval("select count(*) from clip_series") == 0


async def test_admission_repairs_a_grant_that_failed_at_signup(db_pool):
    async with db_pool.acquire() as conn:
        await conn.execute(
            """alter table credit_ledger add constraint injected_failure
               check (reason <> 'trial_grant')"""
        )
    account = await new_account(db_pool, "late.grant@tests.clipsfactory.app")
    async with db_pool.acquire() as conn:
        await conn.execute("alter table credit_ledger drop constraint injected_failure")
    job = await submit(db_pool, account)
    assert job.status == "queued"
    async with db_pool.acquire() as conn:
        assert await conn.fetchval(
            "select balance from credit_balances where user_id = $1", account[0]
        ) == 15


async def test_an_unconfirmed_address_gets_no_trial_video(db_pool):
    account = await new_account(db_pool, "never.clicked@tests.clipsfactory.app", confirm=False)
    with pytest.raises(jobs.JobError) as refused:
        await submit(db_pool, account)
    assert refused.value.code == "no_active_subscription"


async def test_queue_outages_do_not_consume_the_trial(db_pool, trial_account, monkeypatch):
    """Review F9: "try again in a moment" must stay true while Redis is down."""
    monkeypatch.setattr(
        jobs.queue_svc, "enqueue_job", AsyncMock(side_effect=ConnectionError("redis down"))
    )
    for _ in range(3):
        with pytest.raises(jobs.JobError) as refused:
            await submit(db_pool, trial_account)
        assert refused.value.code == "queue_unavailable"
    monkeypatch.setattr(jobs.queue_svc, "enqueue_job", AsyncMock())
    assert (await submit(db_pool, trial_account)).status == "queued"


async def test_no_trial_means_no_admission(db_pool):
    await new_account(db_pool, "first.tester@gmail.com")
    duplicate = await new_account(db_pool, "firsttester+again@gmail.com")
    with pytest.raises(jobs.JobError) as refused:
        await submit(db_pool, duplicate)
    assert refused.value.code == "no_active_subscription"


async def test_paying_after_the_trial_lifts_its_limits(db_pool, trial_account):
    first = await submit(db_pool, trial_account)
    async with db_pool.acquire() as conn:
        await conn.execute("update jobs set status = 'completed' where id = $1", first.id)
        await conn.execute(
            """insert into subscriptions (user_id, plan_code, status, stripe_subscription_id)
               values ($1, 'starter', 'active', 'sub_after_trial')""",
            trial_account[0],
        )
    second = await submit(db_pool, trial_account, "https://youtu.be/bcdefghijkl")
    assert second.status == "queued"
