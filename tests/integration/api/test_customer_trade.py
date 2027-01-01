"""What a customer does: one answer, one account, through the API only, and never asked twice."""

from pathlib import Path

import asyncpg
import pytest
from apply_schema import play_migrations
from test_app_theme import client, events  # noqa: F401

pytestmark = pytest.mark.asyncio

DB = Path(__file__).resolve().parents[3] / "db"
FILE = "20261229040000_what_each_customer_does.sql"


async def trade_of(pool, user_id):
    return await pool.fetchval("select trade from profiles where user_id = $1", user_id)


async def test_the_answer_is_kept_and_can_be_changed(db_pool, client, account, events):  # noqa: F811
    assert await trade_of(db_pool, account[0]) is None
    for trade in ("agency", "clipper"):
        answer = await client.put("/me/trade", json={"trade": trade})
        assert (answer.status_code, answer.json()) == (200, {"trade": trade})
        assert await trade_of(db_pool, account[0]) == trade
    assert events == [("trade_said", {"trade": "agency"}), ("trade_said", {"trade": "clipper"})]


async def test_seeing_the_question_never_replaces_an_answer(db_pool, client, account):  # noqa: F811
    await client.put("/me/trade", json={"trade": "unsaid"})
    assert await trade_of(db_pool, account[0]) == "unsaid"
    await client.put("/me/trade", json={"trade": "creator"})
    answer = await client.put("/me/trade", json={"trade": "unsaid"})
    assert answer.json() == {"trade": "creator"}
    assert await trade_of(db_pool, account[0]) == "creator"


@pytest.mark.parametrize("body", [
    {"trade": "baker"}, {"trade": None}, {}, {"trade": "agency", "is_admin": True}])
async def test_anything_else_is_refused(db_pool, client, account, body):  # noqa: F811
    assert (await client.put("/me/trade", json=body)).status_code == 422
    assert await trade_of(db_pool, account[0]) is None


async def test_no_browser_writes_it_and_the_database_knows_the_answers(db_pool, account):
    async with db_pool.acquire() as conn:
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute("update profiles set trade = 'baker' where user_id = $1", account[0])
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            async with conn.transaction():
                await conn.execute("set local role authenticated")
                await conn.execute("update profiles set trade = 'agency'")


@pytest.mark.parametrize("db_pool", [FILE], indirect=True)
async def test_the_migration_can_be_played_again_and_undone(db_pool, account):
    async with db_pool.acquire() as conn:
        for folder, there in (("migrations", 1), ("rollbacks", 0), ("migrations", 1)):
            for _ in range(2):
                await play_migrations(conn, [DB / folder / FILE])
                assert await conn.fetchval(
                    """select count(*) from information_schema.columns
                        where table_name = 'profiles' and column_name = 'trade'""") == there
    assert await trade_of(db_pool, account[0]) is None
