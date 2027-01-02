from pathlib import Path
from uuid import uuid4

import asyncpg
import pytest
from apply_schema import play_migrations

pytestmark = pytest.mark.asyncio

DB = Path(__file__).resolve().parents[3] / "db"
READ_ONLY = "20261227160000_clients_only_read.sql"


@pytest.mark.parametrize("role", ["anon", "authenticated"])
@pytest.mark.parametrize("write", [
    "insert into analytics_events (user_id, event_name) values ('{me}', 'told')",
    "insert into analytics_events (event_name) values ('told')",
    "update analytics_events set event_name = 'told'",
    "delete from analytics_events",
    "truncate analytics_events",
    "insert into campaigns (user_id, name) values ('{me}', 'mine')",
    "update campaigns set name = 'mine'",
    "delete from campaigns",
    "truncate campaigns cascade",
    "insert into prospect_senders (user_id, name) values ('{me}', 'mine')",
    "update prospects set state = 'yes'",
    "delete from prospects",
    "update prospect_letters set status = 'waiting'",
    "update profiles set full_name = 'Alice'",
    "update profiles set is_admin = true",
    "update profiles set email = 'other@example.com'",
    "update profiles set stripe_customer_id = 'customer_fake'",
    "delete from profiles",
])
async def test_a_browser_writes_nothing_by_itself(db_pool, account, role, write):
    async with db_pool.acquire() as conn:
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            async with conn.transaction():
                await conn.execute(f"set local role {role}")
                await conn.fetchval(
                    "select set_config('request.jwt.claim.sub', $1, true)", str(account[0])
                )
                await conn.execute(write.format(me=account[0]))


async def test_a_browser_still_reads_what_is_its_own(db_pool, account):
    neighbor = uuid4()
    async with db_pool.acquire() as conn:
        await conn.execute(
            "insert into auth.users values ($1, 'neighbor@example.com')", neighbor
        )
        for owner in (account[0], neighbor):
            await conn.execute(
                "insert into campaigns (user_id, name) values ($1, 'seen')", owner)
            await conn.execute(
                "insert into analytics_events (user_id, event_name) values ($1, 'seen')", owner)
            await conn.execute(
                "insert into prospect_senders (user_id, name) values ($1, 'seen')", owner)
            someone = await conn.fetchval(
                """insert into prospects (user_id, profile, profile_key, network)
                   values ($1, 'x.com/seen', 'x.com/seen', 'x') returning id""", owner)
            await conn.execute(
                """insert into prospect_letters (user_id, prospect_id, network)
                   values ($1, $2, 'x')""", owner, someone)
        async with conn.transaction():
            await conn.execute("set local role authenticated")
            await conn.fetchval(
                "select set_config('request.jwt.claim.sub', $1, true)", str(account[0])
            )
            for query in ("select user_id from campaigns where name = 'seen'",
                          "select user_id from analytics_events where event_name = 'seen'",
                          "select user_id from prospect_senders",
                          "select user_id from prospects",
                          "select user_id from prospect_letters",
                          "select user_id from profiles"):
                assert [row["user_id"] for row in await conn.fetch(query)] == [account[0]], query


@pytest.mark.parametrize("db_pool", [READ_ONLY], indirect=True)
async def test_the_right_to_write_can_be_given_back_as_it_was(db_pool, account):
    async with db_pool.acquire() as conn:

        async def rights():
            return [await conn.fetch(query) for query in (
                """select polrelid::regclass::text, polname, polcmd, polroles, polpermissive,
                          pg_get_expr(polqual, polrelid), pg_get_expr(polwithcheck, polrelid)
                     from pg_policy order by 1, 2""",
                """select table_name, grantee, privilege_type
                     from information_schema.role_table_grants
                    where table_schema = 'public' order by 1, 2, 3""",
                """select table_name, column_name, grantee, privilege_type
                     from information_schema.role_column_grants
                    where table_schema = 'public' order by 1, 2, 3, 4""")]

        before, there, back = await rights(), DB / "migrations" / READ_ONLY, DB / "rollbacks" / READ_ONLY
        await play_migrations(conn, [there])
        closed = await rights()
        assert closed != before
        await play_migrations(conn, [there])
        assert await rights() == closed
        await play_migrations(conn, [back])
        assert await rights() == before
        await play_migrations(conn, [back])
        assert await rights() == before
        await play_migrations(conn, [there])
        assert await rights() == closed


async def test_client_cannot_insert_job_bypassing_api(db_pool, account):
    async with db_pool.acquire() as conn:  # noqa: SIM117 -- transaction needs conn
        async with conn.transaction():
            await conn.execute("set local role authenticated")
            await conn.fetchval(
                "select set_config('request.jwt.claim.sub', $1, true)", str(account[0])
            )
            with pytest.raises(asyncpg.InsufficientPrivilegeError):
                async with conn.transaction():
                    await conn.execute(
                        """insert into jobs (user_id, source_url, target_clip_count,
                        credits_estimated) values ($1, 'https://youtu.be/bypass', 10, 0)""",
                        account[0],
                    )


async def test_balance_view_honors_caller_and_other_profile_is_hidden(db_pool, account):
    other = uuid4()
    async with db_pool.acquire() as conn:
        await conn.execute(
            "insert into auth.users values ($1, 'other@example.com')", other
        )
        await conn.execute(
            """insert into credit_ledger (user_id, delta, reason)
                              values ($1, 999, 'subscription_grant')""",
            other,
        )
        async with conn.transaction():
            await conn.execute("set local role authenticated")
            await conn.fetchval(
                "select set_config('request.jwt.claim.sub', $1, true)", str(account[0])
            )
            rows = await conn.fetch("select * from credit_balances")
            assert [(r["user_id"], r["balance"]) for r in rows] == [(account[0], 10)]
            assert (
                await conn.fetchval(
                    "select count(*) from profiles where user_id = $1", other
                )
                == 0
            )
        async with conn.transaction():
            await conn.execute("set local role anon")
            assert await conn.fetchval("select count(*) from credit_balances") == 0


async def test_reporting_views_are_for_the_sql_editor(db_pool, account):
    neighbor = uuid4()
    async with db_pool.acquire() as conn:
        await conn.execute(
            "insert into auth.users values ($1, 'neighbor@example.com')", neighbor
        )
        for owner in (account[0], neighbor):
            await conn.execute(
                "insert into analytics_events (user_id, event_name) values ($1, $2)",
                owner, f"seen by {owner}",
            )
            job = await conn.fetchval(
                """insert into jobs (user_id, source_url, target_clip_count,
                   credits_estimated) values ($1, 'https://youtu.be/view', 1, 1)
                   returning id""",
                owner,
            )
            await conn.execute(
                """insert into clips (job_id, user_id, idx, r2_key, start_seconds,
                   end_seconds) values ($1, $2, 0, 'clips/0.mp4', 1, 20)""",
                job, owner,
            )
        for view in ("clips_with_context", "analytics_daily"):
            for role in ("anon", "authenticated"):
                with pytest.raises(asyncpg.InsufficientPrivilegeError):
                    async with conn.transaction():
                        await conn.execute(f"set local role {role}")
                        await conn.execute(f"select * from {view}")
        # Opened by mistake later, they would still show each reader their own rows only.
        async with conn.transaction():
            await conn.execute(
                "grant select on clips_with_context, analytics_daily to authenticated"
            )
            await conn.execute("set local role authenticated")
            await conn.fetchval(
                "select set_config('request.jwt.claim.sub', $1, true)", str(account[0])
            )
            clips = await conn.fetch("select user_id from clips_with_context")
            events = await conn.fetch("select event_name from analytics_daily")
        assert [r["user_id"] for r in clips] == [account[0]]
        assert [r["event_name"] for r in events] == [f"seen by {account[0]}"]


async def test_feedback_is_read_by_its_author_and_written_by_the_api(db_pool, account):
    neighbor = uuid4()
    async with db_pool.acquire() as conn:
        await conn.execute(
            "insert into auth.users values ($1, 'neighbor@example.com')", neighbor
        )
        clip = await conn.fetchval(
            """with job as (insert into jobs (user_id, source_url, target_clip_count,
                              credits_estimated) values ($1, 'https://youtu.be/note', 1, 1)
                              returning id)
               insert into clips (job_id, user_id, idx, r2_key, start_seconds, end_seconds)
               select id, $1, 0, 'clips/0.mp4', 1, 20 from job returning id""",
            account[0],
        )
        await conn.execute(
            "insert into campaign_feedback (clip_id, user_id, kind) values ($1, $2, 'good')",
            clip, account[0],
        )
        for reader, seen in ((account[0], 1), (neighbor, 0)):
            async with conn.transaction():
                await conn.execute("set local role authenticated")
                await conn.fetchval(
                    "select set_config('request.jwt.claim.sub', $1, true)", str(reader)
                )
                assert await conn.fetchval("select count(*) from campaign_feedback") == seen
                for write in (
                    f"insert into campaign_feedback (clip_id, user_id, kind) "
                    f"values ('{clip}', '{reader}', 'bad')",
                    "update campaign_feedback set kind = 'bad'",
                    "delete from campaign_feedback",
                ):
                    with pytest.raises(asyncpg.InsufficientPrivilegeError):
                        async with conn.transaction():
                            await conn.execute(write)


async def test_what_a_client_reaches_without_the_api_is_this_list_and_nothing_else(db_pool):
    """Supabase opens each new table and view to whoever holds the public key of the site. A table
    is closed by its row rules, a view by reading with the rights of its reader."""
    async with db_pool.acquire() as conn:
        tables = await conn.fetch(
            """select relname, relrowsecurity as by_row,
                      (select string_agg(polcmd::text, '' order by polcmd)
                         from pg_policy where polrelid = c.oid) as rules
                 from pg_class c
                where relnamespace = 'public'::regnamespace and relkind in ('r', 'p')"""
        )
        views = await conn.fetch(
            """select relname from pg_class c
                where relnamespace = 'public'::regnamespace and relkind in ('v', 'm')
                  and reloptions @> '{security_invoker=true}' is not true
                  and (has_table_privilege('anon', oid, 'select')
                       or has_table_privilege('authenticated', oid, 'select'))"""
        )
    assert [table["relname"] for table in tables if not table["by_row"]] == []
    # r: read. Their rows only, but for the plans. What they write goes through the API.
    assert {table["relname"]: table["rules"] for table in tables if table["rules"]} == {
        "analytics_events": "r",
        "campaign_feedback": "r",
        "campaigns": "r",
        "clip_series": "r",
        "clip_words": "r",
        "clips": "r",
        "credit_ledger": "r",
        "jobs": "r",
        "plan_definitions": "r",
        "profiles": "r",
        "prospect_letters": "r",
        "prospect_senders": "r",
        "prospects": "r",
        "subscriptions": "r",
    }
    assert [view["relname"] for view in views] == ["public_stats"]
