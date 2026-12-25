"""The theme of the signed-in app: one field, one account, through the API only."""

import asyncpg
import pytest
import pytest_asyncio
from app.auth import CurrentUser, current_user
from app.routers import me
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

pytestmark = pytest.mark.asyncio


@pytest.fixture
def events(db_pool, monkeypatch):
    recorded = []
    monkeypatch.setattr(me, "get_pool", lambda: db_pool)
    monkeypatch.setattr(me.analytics, "fire_and_forget", lambda _call: None)
    monkeypatch.setattr(
        me.analytics, "track_with_pool",
        lambda _pool, **event: recorded.append((event["event_name"], event["properties"])),
    )
    return recorded


@pytest_asyncio.fixture
async def client(events, account):
    app = FastAPI()
    app.include_router(me.router)
    app.dependency_overrides[current_user] = lambda: CurrentUser(str(account[0]), None, "")
    async with AsyncClient(transport=ASGITransport(app), base_url="http://test") as http:
        yield http


async def theme_of(pool, user_id) -> str | None:
    async with pool.acquire() as conn:
        return await conn.fetchval("select app_theme from profiles where user_id = $1", user_id)


async def test_an_account_saves_its_theme_and_only_its_own(db_pool, client, account, events):
    async with db_pool.acquire() as conn:
        other = await conn.fetchval(
            "insert into auth.users (id, email) values (gen_random_uuid(), 'other@example.com') "
            "returning id"
        )
    assert await theme_of(db_pool, account[0]) is None
    answer = await client.put("/me/theme", json={"theme": "encre", "source": "first_run"})
    assert (answer.status_code, answer.json()) == (200, {"saved": True})
    assert await theme_of(db_pool, account[0]) == "encre"
    assert await theme_of(db_pool, other) is None
    assert events == [("app_theme_chosen", {"theme": "encre", "from": "first_run"})]


async def test_showing_the_question_never_replaces_a_choice(db_pool, client, account, events):
    await client.put("/me/theme", json={"theme": "montage", "source": "shown"})
    assert await theme_of(db_pool, account[0]) == "montage"
    await client.put("/me/theme", json={"theme": "bleu", "source": "menu"})
    await client.put("/me/theme", json={"theme": "montage", "source": "shown"})
    assert await theme_of(db_pool, account[0]) == "bleu"
    assert [name for name, _ in events] == [
        "app_theme_shown", "app_theme_chosen", "app_theme_shown"
    ]


@pytest.mark.parametrize("body", [
    {"theme": "violet", "source": "menu"},
    {"theme": None, "source": "menu"},
    {"theme": "encre", "source": "elsewhere"},
    {"theme": "encre"},
    {"theme": "encre", "source": "menu", "is_admin": True},
    {"theme": "encre", "source": "menu", "user_id": "00000000-0000-0000-0000-000000000000"},
])
async def test_anything_but_a_known_theme_is_refused(db_pool, client, account, events, body):
    assert (await client.put("/me/theme", json=body)).status_code == 422
    assert await theme_of(db_pool, account[0]) is None and events == []
    async with db_pool.acquire() as conn:
        assert not await conn.fetchval(
            "select is_admin from profiles where user_id = $1", account[0])


async def test_the_api_works_before_the_migration(db_pool, client, events):
    async with db_pool.acquire() as conn:
        await conn.execute("alter table profiles drop column app_theme")
    answer = await client.put("/me/theme", json={"theme": "encre", "source": "menu"})
    assert (answer.status_code, answer.json()) == (200, {"saved": False})
    assert (await client.get("/me")).status_code == 200


async def test_the_database_refuses_unknown_values_and_direct_writes(db_pool, account):
    async with db_pool.acquire() as conn:
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute(
                "update profiles set app_theme = 'violet' where user_id = $1", account[0])
        for column, value in (("app_theme", "'encre'"), ("is_admin", "true")):
            with pytest.raises(asyncpg.InsufficientPrivilegeError):
                async with conn.transaction():
                    await conn.execute("set local role authenticated")
                    await conn.execute(
                        "select set_config('request.jwt.claim.sub', $1, true)", str(account[0]))
                    await conn.execute(
                        f"update profiles set {column} = {value} where user_id = $1", account[0])
        async with conn.transaction():
            await conn.execute("set local role authenticated")
            await conn.execute(
                "select set_config('request.jwt.claim.sub', $1, true)", str(account[0]))
            assert await conn.fetchval("select count(app_theme) from profiles") == 0
