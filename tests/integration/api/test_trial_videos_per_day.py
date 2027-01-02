"""Free trials share one machine and one model key with the customers who pay: the whole product
takes a number of them a day (TRIAL_VIDEOS_PER_DAY), and says when the next place opens."""

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from app.auth import current_user
from app.rate_limit import limiter
from app.routers import jobs as jobs_router
from app.schemas import JobCreate
from app.services import jobs
from app.settings import Settings
from fastapi import FastAPI

from test_trial_admission import new_account, submit

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def places(monkeypatch):
    """Two trials a day here; a test may change the number, as the operator does."""
    chosen = SimpleNamespace(trial_videos_per_day=2)
    monkeypatch.setattr(jobs, "get_settings", lambda: chosen)
    monkeypatch.setattr(jobs.queue_svc, "enqueue_job", AsyncMock())
    return chosen


async def newcomer(pool, name):
    return await new_account(pool, f"{name}@tests.clipsfactory.app")


async def sent(pool, name, *, hours_ago=0.0, status=None, code=None):
    """A trial video sent some hours ago, and how it ended."""
    account = await newcomer(pool, name)
    video = await submit(pool, account)
    async with pool.acquire() as conn:
        await conn.execute(
            "update trial_videos set sent_at = now() - $2 * interval '1 hour' where job_id = $1",
            video.id, hours_ago,
        )
        if status is not None:
            await conn.execute(
                "update jobs set status = $2, error_code = $3 where id = $1", video.id, status, code
            )
    return account


async def refused(pool, account) -> jobs.JobError:
    with pytest.raises(jobs.JobError) as refusal:
        await submit(pool, account)
    assert refusal.value.code == "trials_full"
    return refusal.value


async def test_the_day_is_full_for_everybody_until_its_first_video_is_a_day_old(db_pool):
    await sent(db_pool, "first", hours_ago=20)
    await sent(db_pool, "second", hours_ago=3)
    third = await newcomer(db_pool, "third")
    refusal = await refused(db_pool, third)
    wait = refusal.retry_at - datetime.now(UTC)
    assert timedelta(hours=3, minutes=59) < wait <= timedelta(hours=4)
    assert f"{refusal.retry_at:%H:%M} UTC" in refusal.message

    async with db_pool.acquire() as conn:
        # Nothing was made, and the trial is still theirs.
        assert await conn.fetchval("select count(*) from jobs where user_id = $1", third[0]) == 0
        assert not await conn.fetchval(
            "select trial_used from trial_entitlements where user_id = $1", third[0]
        )
        await conn.execute("update trial_videos set sent_at = sent_at - interval '4 hours'")
    assert (await submit(db_pool, third)).status == "queued"


async def test_the_campaign_of_a_refused_video_is_not_made_either(db_pool, places):
    places.trial_videos_per_day = 0
    user_id, _ = await newcomer(db_pool, "no.campaign")
    async with db_pool.acquire() as conn:
        with pytest.raises(jobs.JobError):
            await jobs.create_job(
                conn, user_id=user_id, payload=JobCreate(source_url="https://youtu.be/abcdefghijk")
            )
        assert await conn.fetchval("select count(*) from campaigns where user_id = $1", user_id) == 1


async def test_a_paying_customer_never_meets_this_limit(db_pool, places):
    places.trial_videos_per_day = 0
    customer = await newcomer(db_pool, "customer")
    async with db_pool.acquire() as conn:
        await conn.execute(
            """insert into subscriptions (user_id, plan_code, status, stripe_subscription_id)
               values ($1, 'starter', 'active', 'sub_paying')""",
            customer[0],
        )
    assert (await submit(db_pool, customer)).status == "queued"
    async with db_pool.acquire() as conn:
        assert await conn.fetchval("select count(*) from trial_videos") == 0


async def test_no_trial_at_all_says_no_hour(db_pool, places):
    places.trial_videos_per_day = 0
    refusal = await refused(db_pool, await newcomer(db_pool, "closed"))
    assert refusal.retry_at is None and "retry_at" not in refusal.detail()


@pytest.mark.parametrize(
    ("status", "code"),
    [("queued", None), ("rendering", None), ("completed", None),
     ("completed", "clips_missing"), *(("failed", code) for code in jobs.EMPTY_VIDEO_CODES)],
)
async def test_a_video_that_was_watched_takes_its_place(db_pool, status, code):
    await sent(db_pool, "one", hours_ago=2, status=status, code=code)
    await sent(db_pool, "two", hours_ago=1)
    await refused(db_pool, await newcomer(db_pool, "three"))


@pytest.mark.parametrize(
    ("status", "code"),
    [("canceled", None),
     *(("failed", code) for code in (
         "internal_error", "provider_unavailable", "worker_interrupted", "source_blocked",
         "download_failed", "invalid_url", "video_too_long"))],
)
async def test_our_failure_a_wrong_link_or_a_change_of_mind_gives_the_place_back(
    db_pool, status, code
):
    await sent(db_pool, "one", hours_ago=2, status=status, code=code)
    await sent(db_pool, "two", hours_ago=1)
    assert (await submit(db_pool, await newcomer(db_pool, "three"))).status == "queued"


async def test_deleting_an_account_opens_no_place(db_pool):
    first = await sent(db_pool, "first", hours_ago=2, status="completed")
    await sent(db_pool, "second", hours_ago=1)
    async with db_pool.acquire() as conn:
        await conn.execute("delete from auth.users where id = $1", first[0])
        assert await conn.fetchval("select count(*) from jobs where user_id = $1", first[0]) == 0
    await refused(db_pool, await newcomer(db_pool, "third"))


async def test_one_domain_does_not_take_the_places_of_everybody(db_pool, places):
    places.trial_videos_per_day = 25

    async def trial(address):
        return await submit(db_pool, await new_account(db_pool, address))

    for name in "abc":
        await trial(f"{name}@Nolwa.Tests.clipsfactory.app")
    with pytest.raises(jobs.JobError) as refusal:
        await trial("d@nolwa.tests.clipsfactory.app")
    assert refusal.value.code == "trials_full"
    assert refusal.value.retry_at - datetime.now(UTC) > timedelta(hours=23)
    await trial("d@autre-nolwa.fr")
    for name in "efghi":
        await trial(f"{name}@gmail.com")
        await trial(f"{name}@yahoo.co.uk")


@pytest.mark.parametrize("bought", ["studio-nolwa.fr", "studio-nolwa.co.uk"])
async def test_a_name_before_the_domain_is_the_same_domain(db_pool, places, bought):
    places.trial_videos_per_day = 25
    for before in ("a", "gmail", "x.y"):
        await submit(db_pool, await new_account(db_pool, f"me@{before}.{bought}"))
    await refused(db_pool, await new_account(db_pool, f"me@{bought}"))
    await submit(db_pool, await new_account(db_pool, f"me@other-{bought}"))


@pytest.mark.parametrize(
    ("status", "code"),
    [("failed", "provider_unavailable"), ("failed", "video_too_long"), ("canceled", None)],
)
async def test_what_gives_a_place_back_gives_it_back_to_its_domain(db_pool, places, status, code):
    places.trial_videos_per_day = 25
    for name in "abcd":
        await sent(db_pool, name, status=status, code=code)
    assert await submit(db_pool, await newcomer(db_pool, "e"))


async def test_nobody_is_refused_for_their_own_tries(db_pool, places):
    """Their trial has its own count; the domain counts the others."""
    places.trial_videos_per_day = 25
    account = await newcomer(db_pool, "a")
    for _ in range(3):
        async with db_pool.acquire() as conn:
            row = await conn.fetchval(
                """insert into jobs (user_id, source_url, target_clip_count, credits_estimated,
                                     status, error_code, finished_at)
                   values ($1, 'https://youtu.be/test', 1, 1, 'failed', 'no_speech',
                           now() - interval '2 days') returning id""",
                account[0],
            )
            await conn.execute("insert into trial_videos (job_id) values ($1)", row)
    async with db_pool.acquire() as conn:
        await jobs.refuse_when_the_day_of_trials_is_full(conn, account[0])


async def test_two_trials_sent_together_do_not_share_the_last_place(db_pool):
    """Both have to be waiting for their turn to count, or the last place could be given twice."""
    await sent(db_pool, "first", hours_ago=1)
    pair = [await newcomer(db_pool, name) for name in ("left", "right")]
    async with db_pool.acquire() as turn, db_pool.acquire() as watch:
        held = turn.transaction()
        await held.start()
        await turn.execute(jobs.TRIAL_PLACES_LOCK)
        sending = [asyncio.create_task(submit(db_pool, account)) for account in pair]
        for _ in range(200):
            waiting = await watch.fetchval(
                """select count(*) from pg_locks l join pg_database d on d.oid = l.database
                    where l.locktype = 'advisory' and not l.granted
                      and d.datname = current_database()"""
            )
            if waiting == 2:
                break
            await asyncio.sleep(0.02)
        assert waiting == 2
        await held.rollback()
        ended = await asyncio.gather(*sending, return_exceptions=True)
    assert sorted(getattr(end, "code", "sent") for end in ended) == ["sent", "trials_full"]


async def test_the_answer_is_a_429_with_the_hour(db_pool, monkeypatch):
    await sent(db_pool, "first", hours_ago=5)
    await sent(db_pool, "second", hours_ago=1)
    user_id, campaign_id = await newcomer(db_pool, "third")
    async with db_pool.acquire() as conn:
        opens = await conn.fetchval("select min(sent_at) + interval '24 hours' from trial_videos")
    app = FastAPI()
    app.state.limiter = limiter
    monkeypatch.setattr(limiter, "enabled", False)
    monkeypatch.setattr(jobs_router, "get_pool", lambda: db_pool)
    app.include_router(jobs_router.router)
    app.dependency_overrides[current_user] = lambda: SimpleNamespace(user_id=user_id)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://api"
    ) as client:
        answer = await client.post(
            "/jobs", json={"campaign_id": campaign_id, "source_url": "https://youtu.be/abcdefghijk"}
        )
    detail = answer.json()["detail"]
    assert (answer.status_code, detail["code"]) == (429, "trials_full")
    assert datetime.fromisoformat(detail["retry_at"]) == opens


async def test_a_client_reads_and_writes_nothing_of_the_count(db_pool):
    async with db_pool.acquire() as conn:
        for role in ("anon", "authenticated"):
            assert not await conn.fetchval(
                """select has_table_privilege($1, 'public.trial_videos', 'select')
                       or has_table_privilege($1, 'public.trial_videos', 'insert')
                       or has_table_privilege($1, 'public.trial_videos', 'update')
                       or has_table_privilege($1, 'public.trial_videos', 'delete')""",
                role,
            )


async def test_twenty_five_a_day_unless_the_operator_says_otherwise():
    assert Settings.model_fields["trial_videos_per_day"].default == 25
