"""What the letters go by: when somebody was last in their space, and whether they want any."""

import pytest
import pytest_asyncio
from app.auth import CurrentUser, current_user
from app.routers import me
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def client(db_pool, account, monkeypatch):
    monkeypatch.setattr(me, "get_pool", lambda: db_pool)
    app = FastAPI()
    app.include_router(me.router)
    app.dependency_overrides[current_user] = lambda: CurrentUser(str(account[0]), None, "")
    async with AsyncClient(transport=ASGITransport(app), base_url="http://test") as http:
        yield http


async def profile(pool, user_id):
    async with pool.acquire() as conn:
        return await conn.fetchrow(
            "select here_at, language, letters, written_at from profiles where user_id = $1",
            user_id,
        )


async def test_a_visit_is_written_down_for_its_own_account(db_pool, client, account):
    async with db_pool.acquire() as conn:
        other = await conn.fetchval(
            "insert into auth.users (id, email) values (gen_random_uuid(), 'other@example.com') "
            "returning id"
        )
    before = await profile(db_pool, account[0])
    assert (before["here_at"], before["language"], before["letters"]) == (None, None, True)
    assert (await client.put("/me/here", json={"language": "en"})).status_code == 204
    first = await profile(db_pool, account[0])
    assert first["here_at"] is not None and first["language"] == "en"
    await client.put("/me/here", json={"language": "fr"})
    again = await profile(db_pool, account[0])
    assert again["here_at"] > first["here_at"] and again["language"] == "fr"
    assert (await profile(db_pool, other))["here_at"] is None


async def test_an_account_stops_the_letters_and_takes_them_back(db_pool, client, account):
    for wanted in (False, True):
        answer = await client.put("/me/letters", json={"wanted": wanted})
        assert (answer.status_code, answer.json()) == (200, {"wanted": wanted})
        assert (await profile(db_pool, account[0]))["letters"] is wanted


@pytest.mark.parametrize("path, body", [
    ("/me/here", {}),
    ("/me/here", {"language": "de"}),
    ("/me/here", {"language": "fr", "here_at": "2020-01-01"}),
    ("/me/letters", {}),
    ("/me/letters", {"wanted": None}),
    ("/me/letters", {"wanted": True, "email": "x@example.com"}),
])
async def test_nothing_else_of_a_profile_can_be_written(client, path, body):
    assert (await client.put(path, json=body)).status_code == 422


@pytest.mark.parametrize("db_pool", ["20261231120000_letter_when_it_is_over.sql"], indirect=True)
async def test_a_visit_costs_nothing_before_the_migration(client):
    assert (await client.put("/me/here", json={"language": "fr"})).status_code == 204
