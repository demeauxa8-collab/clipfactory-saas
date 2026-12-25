"""A pasted link is enough: the video gets its campaign, and its owner puts right what was found."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from app.auth import current_user
from app.routers import jobs as jobs_router
from app.schemas import JobCreate, SeriesCreate
from app.services import jobs, series
from fastapi import FastAPI

pytestmark = pytest.mark.asyncio

ONE, OTHER = "https://youtu.be/aaaaaaaaaaa", "https://youtu.be/bbbbbbbbbbb"
FOUND = {
    "people": [{"name": "Odile Marchetti", "role": "guest", "voice": "personne 1",
                "known_for": "trois boulangeries",
                "facts": [{"says": "A commencé à seize ans.", "source": "page"}]}],
    "stars": ["Odile Marchetti"], "audience": "Ceux qui veulent ouvrir.",
    "works": [], "words": ["fournil"], "avoid": [],
}


@pytest.fixture(autouse=True)
def quiet_queue(monkeypatch):
    monkeypatch.setattr(jobs.queue_svc, "enqueue_job", AsyncMock())


async def send(pool, account, url, **more):
    async with pool.acquire() as conn:
        return await jobs.create_job(
            conn, user_id=str(account[0]), payload=JobCreate(source_url=url, **more)
        )


async def end(pool, job):
    """Its turn is over: the account may send another one."""
    await pool.execute(
        "update jobs set status = 'completed', finished_at = now() where id = $1", job.id
    )


async def campaigns(pool):
    return await pool.fetch(
        "select id::text, name, origin from campaigns where origin = 'video' order by created_at"
    )


async def test_a_video_sent_alone_gets_a_campaign_of_its_own(db_pool, account):
    job = await send(db_pool, account, ONE + "?si=who-shared-it")
    made = await campaigns(db_pool)
    assert [tuple(row) for row in made] == [(job.campaign_id, "youtu.be/aaaaaaaaaaa", "video")]
    assert job.source_url == "https://www.youtube.com/watch?v=aaaaaaaaaaa"


async def test_the_same_video_comes_back_to_its_campaign(db_pool, account):
    first = await send(db_pool, account, ONE)
    await end(db_pool, first)
    again = await send(db_pool, account, "https://m.youtube.com/watch?v=aaaaaaaaaaa&t=40")
    await end(db_pool, again)
    other = await send(db_pool, account, OTHER)
    assert again.campaign_id == first.campaign_id != other.campaign_id
    assert len(await campaigns(db_pool)) == 2


async def test_a_campaign_its_owner_made_is_never_taken_for_the_one_of_a_video(db_pool, account):
    chosen = await send(db_pool, account, ONE, campaign_id=str(account[1]))
    assert chosen.campaign_id == str(account[1])
    await end(db_pool, chosen)
    alone = await send(db_pool, account, ONE)
    assert alone.campaign_id != str(account[1])


async def test_a_refused_video_leaves_no_campaign(db_pool, account):
    await db_pool.execute("delete from credit_ledger")
    with pytest.raises(jobs.JobError):
        await send(db_pool, account, ONE)
    assert await campaigns(db_pool) == []


async def test_the_videos_of_a_series_share_one_campaign(db_pool, account):
    async with db_pool.acquire() as conn:
        await conn.execute("update subscriptions set plan_code = 'pro'")
        made = await series.create_series(
            conn, user_id=str(account[0]), payload=SeriesCreate(source_urls=[ONE, OTHER])
        )
    assert {job.campaign_id for job in made.jobs} == {made.campaign_id}
    assert [row["name"] for row in await campaigns(db_pool)] == ["youtu.be/aaaaaaaaaaa"]


@pytest.fixture
def client(db_pool, account, monkeypatch):
    monkeypatch.setattr(jobs_router, "get_pool", lambda: db_pool)
    monkeypatch.setattr(jobs_router.analytics, "fire_and_forget", lambda coroutine: coroutine.close())
    here = SimpleNamespace(user=str(account[0]))
    app = FastAPI()
    app.include_router(jobs_router.router)
    app.dependency_overrides[current_user] = lambda: SimpleNamespace(user_id=here.user)

    async def correct(job_id, **changes):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as http:
            return await http.patch(f"/jobs/{job_id}/dossier", json=changes)

    here.correct = correct
    return here


async def found_about(pool, account):
    job = await send(pool, account, ONE)
    await pool.execute("update jobs set dossier = $2 where id = $1", job.id, json.dumps(FOUND))
    return job.id


async def test_its_owner_puts_right_one_field_at_a_time(db_pool, account, client):
    job_id = await found_about(db_pool, account)
    first = await client.correct(job_id, audience="Les apprentis.", stars=[])
    assert (first.status_code, first.json()["audience"]) == (200, "Les apprentis.")
    second = await client.correct(job_id, words=["levain"], audience="Les patrons.")
    kept = {"audience": "Les patrons.", "stars": [], "words": ["levain"]}
    assert {name: value for name, value in second.json().items() if value is not None} == kept
    row = await db_pool.fetchrow("select dossier, dossier_by_owner from jobs where id = $1", job_id)
    assert json.loads(row["dossier_by_owner"]) == kept
    assert json.loads(row["dossier"]) == FOUND  # what was found is still there


async def test_nobody_puts_right_the_video_of_somebody_else(db_pool, account, client):
    job_id = await found_about(db_pool, account)
    client.user = "00000000-0000-4000-8000-000000000000"
    assert (await client.correct(job_id, audience="Moi.")).status_code == 404
    assert await db_pool.fetchval("select dossier_by_owner from jobs") is None


async def test_there_is_nothing_to_put_right_before_something_was_found(db_pool, account, client):
    job = await send(db_pool, account, ONE)
    assert (await client.correct(job.id, audience="Moi.")).status_code == 404


@pytest.mark.parametrize(
    "changes",
    [
        {"audience": "a" * 401},
        {"stars": ["un", "deux", "trois"]},
        {"people": [{"name": ""}]},
        {"people": [{"name": "Odile", "role": "vedette"}]},
        {"words": ["a" * 41]},
    ],
)
async def test_what_the_worker_could_not_read_is_refused(db_pool, account, client, changes):
    job_id = await found_about(db_pool, account)
    assert (await client.correct(job_id, **changes)).status_code == 422
    assert await db_pool.fetchval("select dossier_by_owner from jobs") is None
