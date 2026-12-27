"""A waiting customer knows their place, knows when we are stopped, and can leave the queue."""

import ast
import json
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
import pytest_asyncio
from app.routers import jobs
from app.services import service_state
from fastapi import HTTPException

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def service(db_pool, monkeypatch):
    state = SimpleNamespace(status={"state": "ready", "credit": "ok"})

    async def get(_key):
        return None if state.status is None else json.dumps(state.status)

    monkeypatch.setattr(jobs, "get_pool", lambda: db_pool)
    monkeypatch.setattr(service_state, "get_redis", lambda: SimpleNamespace(get=get))
    return state


def worker_choice() -> str:
    """The query the worker picks its next single video with, read from its source."""
    source = Path(__file__).resolve().parents[3] / "apps/worker/app/main.py"
    return next(
        ast.literal_eval(node.value)
        for node in ast.parse(source.read_text()).body
        if isinstance(node, ast.Assign) and node.targets[0].id == "NEXT_SINGLE_JOB_SQL"
    )


async def new_account(pool, *, paid=True):
    user_id = uuid4()
    async with pool.acquire() as conn:
        await conn.execute(
            "insert into auth.users (id, email, email_confirmed_at) values ($1, $2, now())",
            user_id, f"{user_id.hex[:10]}@tests.clipsfactory.app",
        )
        if paid:
            await conn.execute(
                """insert into subscriptions (user_id, plan_code, status, stripe_subscription_id)
                   values ($1, 'starter', 'active', $2)""",
                user_id, f"sub_{user_id.hex[:12]}",
            )
    return user_id


async def video(pool, user_id, *, waited=0, status="queued", retries=0):
    async with pool.acquire() as conn:
        return str(await conn.fetchval(
            """insert into jobs (user_id, source_url, target_clip_count, credits_estimated,
                                 status, queued_at, retry_count)
               values ($1, 'https://youtu.be/test', 3, 1, $2, now() - $3 * interval '1 minute', $4)
               returning id""",
            user_id, status, waited, retries,
        ))


async def waiting(job_id, user_id):
    return (await jobs.get_job(job_id, SimpleNamespace(user_id=str(user_id)))).waiting


@pytest_asyncio.fixture
async def queue(db_pool):
    """One video being made, then a paid one, a trial sent earlier, and the last paid one."""
    running, first, trial, last = [
        await new_account(db_pool, paid=paid) for paid in (True, True, False, True)
    ]
    await video(db_pool, running, status="transcribing", waited=30)
    return {
        "first": (await video(db_pool, first, waited=10), first),
        "trial": (await video(db_pool, trial, waited=20), trial),
        "last": (await video(db_pool, last, waited=5), last),
    }


@pytest.mark.parametrize(
    ("trial_waited", "expected"),
    [(119, {"first": 1, "last": 2, "trial": 3}),
     # Two hours are enough: customers no longer go before it.
     (121, {"trial": 1, "first": 2, "last": 3})],
)
async def test_the_place_is_the_one_the_worker_will_follow(
    db_pool, queue, trial_waited, expected
):
    async with db_pool.acquire() as conn:
        await conn.execute(
            "update jobs set queued_at = now() - $2 * interval '1 minute' where id = $1",
            queue["trial"][0], trial_waited,
        )
    places = {name: (await waiting(*video)).ahead for name, video in queue.items()}
    assert places == expected
    async with db_pool.acquire() as conn:
        for name in sorted(places, key=places.get):
            job_id = queue[name][0]
            assert str(await conn.fetchval(worker_choice())) == job_id
            await conn.execute("update jobs set status = 'completed' where id = $1", job_id)


async def test_a_customer_is_told_of_one_old_trial_not_of_all_of_them(db_pool):
    old = [await new_account(db_pool, paid=False) for _ in range(3)]
    videos = [(await video(db_pool, user, waited=180 - n), user) for n, user in enumerate(old)]
    customer = await new_account(db_pool)
    made = await video(db_pool, customer, status="completed")
    sent = (await video(db_pool, customer), customer)
    async with db_pool.acquire() as conn:
        await conn.execute("update jobs set started_at = now() where id = $1", made)

    async def places():
        return [(await waiting(*one)).ahead for one in (*videos, sent)]

    async def worker_picks(started):
        async with db_pool.acquire() as conn:
            job_id = str(await conn.fetchval(worker_choice()))
            await conn.execute(
                "update jobs set status = 'transcribing', started_at = now() where id = $1", job_id
            )
        assert job_id == started[0]

    # The oldest takes the trials' turn of this hour, the others wait behind the customer.
    assert await places() == [0, 2, 3, 1]
    await worker_picks(videos[0])
    assert (await waiting(*sent)).ahead == 1  # the one being made, and nobody else
    await worker_picks(sent)
    assert [(await waiting(*one)).ahead for one in videos[1:]] == [2, 3]


async def test_only_a_waiting_video_has_a_place(db_pool, account):
    for status in ("transcribing", "completed", "failed"):
        job_id = await video(db_pool, account[0], status=status)
        assert await waiting(job_id, account[0]) is None


@pytest.mark.parametrize(
    ("status", "expected"),
    [({"state": "ready", "credit": "low"}, "ready"), ({"state": "paused", "credit": "low"}, "paused"),
     (None, "silent")],
)
async def test_the_customer_is_told_when_we_are_stopped(
    db_pool, account, service, status, expected
):
    service.status = status
    job_id = await video(db_pool, account[0])
    assert (await waiting(job_id, account[0])).service == expected


async def cancel(job_id, user_id):
    route = jobs.cancel_job.__wrapped__  # without its rate limit
    return await route(None, job_id, SimpleNamespace(user_id=str(user_id)))


async def test_a_waiting_video_can_be_canceled_once(db_pool, account):
    job_id = await video(db_pool, account[0])
    assert (await cancel(job_id, account[0])).status == "canceled"
    with pytest.raises(HTTPException) as refused:
        await cancel(job_id, account[0])
    assert (refused.value.status_code, refused.value.detail["code"]) == (409, "not_waiting")


@pytest.mark.parametrize("status", ["downloading", "rendering", "completed", "failed"])
async def test_a_video_that_started_cannot_be_canceled(db_pool, account, status):
    job_id = await video(db_pool, account[0], status=status)
    with pytest.raises(HTTPException) as refused:
        await cancel(job_id, account[0])
    assert refused.value.status_code == 409


async def test_nobody_else_can_cancel(db_pool, account):
    job_id = await video(db_pool, account[0])
    with pytest.raises(HTTPException) as refused:
        await cancel(job_id, uuid4())
    assert refused.value.status_code == 404
    async with db_pool.acquire() as conn:
        assert await conn.fetchval("select status::text from jobs where id = $1", job_id) == "queued"


async def test_canceling_a_restarted_video_keeps_its_ready_clip(db_pool, account):
    job_id = await video(db_pool, account[0], retries=1)
    async with db_pool.acquire() as conn:
        await conn.execute(
            """insert into clips (job_id, user_id, idx, start_seconds, end_seconds, r2_key)
               values ($1, $2, 0, 1, 20, 'clips/0.mp4')""",
            job_id, account[0],
        )
        await conn.execute(
            """insert into credit_ledger (user_id, delta, reason, job_id)
               values ($1, -2, 'job_debit', $2), ($1, 1, 'job_refund', $2)""",
            account[0], job_id,
        )
    job = await cancel(job_id, account[0])
    assert (job.status, job.error_code, job.credits_charged) == ("completed", "clips_missing", 1)
    async with db_pool.acquire() as conn:  # the clip it keeps stays paid
        assert await conn.fetchval("select sum(delta) from credit_ledger") == 9
