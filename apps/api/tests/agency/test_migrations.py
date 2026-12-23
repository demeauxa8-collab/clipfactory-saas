from uuid import uuid4

import pytest
from starlette.requests import Request

from app import db
from app.agency.access import active_organization
from app.agency.library import LibraryFilters, list_library_clips
from app.auth import CurrentUser

from .conftest import AGENCY_MIGRATIONS, ROOT, schema

pytestmark = pytest.mark.asyncio

# What the agency adds to the tables of solo accounts. A restrictive policy only narrows.
AGENCY_POLICIES = {
    "campaigns_select_agency",
    "campaigns_delete_personal",
    "campaign_feedback_visible_clip",
    "clip_series_select_agency",
    "clip_series_hide_left_agency",
    "clips_select_agency",
    "clips_hide_left_agency",
    "jobs_select_agency",
    "jobs_hide_left_agency",
}


async def test_real_legacy_data_backfill_and_schema_replay(empty_pool, tmp_path, monkeypatch):
    legacy = tmp_path / "db" / "migrations"
    legacy.mkdir(parents=True)
    for path in (ROOT / "db/migrations").glob("*.sql"):
        if path not in AGENCY_MIGRATIONS:
            (legacy / path.name).write_text(path.read_text())
    user_id = uuid4()
    async with empty_pool.acquire() as conn:
        with monkeypatch.context() as legacy_schema:
            legacy_schema.setattr(schema, "ROOT", tmp_path)
            await schema.apply_schema(conn)
        await conn.execute("insert into auth.users values($1,'legacy@example.test')", user_id)
        campaign_id = await conn.fetchval(
            "insert into campaigns(user_id,name) values($1,'Existing') returning id", user_id
        )
        job_id = await conn.fetchval(
            """insert into jobs(user_id,campaign_id,source_url,target_clip_count,
            credits_estimated,status) values($1,$2,'https://youtu.be/source00004',1,1,
            'completed') returning id""",
            user_id,
            campaign_id,
        )
        clip_id = await conn.fetchval(
            """insert into clips(user_id,job_id,idx,start_seconds,end_seconds,r2_key)
            values($1,$2,0,10,40,'clips/existing.mp4') returning id""",
            user_id,
            job_id,
        )

        async def original_contract():
            return (
                await conn.fetch("select * from pg_policies order by tablename,policyname"),
                await conn.fetchval(
                    "select pg_get_functiondef('public.handle_new_user()'::regprocedure)"
                ),
                await conn.fetch("select * from plan_definitions order by code"),
                await conn.fetch(
                    "select enumlabel from pg_enum where enumtypid='credit_reason'::regtype "
                    "order by enumsortorder"
                ),
            )

        before = await original_contract()
        original_tables = {row["tablename"] for row in before[0]}
        for _ in range(2):
            for path in AGENCY_MIGRATIONS:
                await conn.execute(path.read_text())
            after = await original_contract()
            kept = [r for r in after[0] if r["tablename"] in original_tables]
            added = {r["policyname"] for r in kept if r not in before[0]}
            assert before[0] == [r for r in kept if r["policyname"] not in added]
            assert added == AGENCY_POLICIES
            assert before[1:] == after[1:]
        assert await conn.fetchval("select count(*) from organizations") == 1
        assert await conn.fetchval("select role from organization_members") == "owner"
        assert await conn.fetchval("select workflow_status from clips") == "new"
        assert await conn.fetchval("select count(*) from clip_status_events") == 1
        assert await conn.fetchval("select assignee_user_id from clips") is None
        assert await conn.fetchval("select tags from clips") == []
        assert await conn.fetchval("select internal_note from clips") == ""
        async with conn.transaction():
            await conn.execute("set local role authenticated")
            await conn.fetchval("select set_config('request.jwt.claim.sub',$1,true)", str(user_id))
            assert await conn.fetchval("select id from clips") == clip_id
            assert await conn.fetchval("select id from campaigns") == campaign_id
    monkeypatch.setattr(db, "get_pool", lambda: empty_pool)
    user = CurrentUser(str(user_id), "legacy@example.test", "authenticated")
    org = await active_organization(Request({"type": "http", "headers": []}), user)
    assert org.kind == "personal"
    result = await list_library_clips(LibraryFilters(), org)
    assert [r["id"] for r in result["items"]] == [clip_id]


async def test_new_tables_are_read_only_or_private_for_client_roles(pool):
    readable = {
        "organizations",
        "organization_members",
        "clients",
        "brand_kits",
        "campaign_briefs",
        "clip_status_events",
    }
    private = {
        "organization_invites",
        "organization_invite_events",
        "review_links",
        "clip_reviews",
        "library_exports",
    }
    async with pool.acquire() as conn:
        for role in ("anon", "authenticated"):
            for table in sorted(readable | private):
                assert await conn.fetchval(
                    "select has_table_privilege($1,$2,'SELECT')", role, table
                ) == (role == "authenticated" and table in readable)
                for privilege in ("INSERT", "UPDATE", "DELETE", "TRUNCATE"):
                    assert not await conn.fetchval(
                        "select has_table_privilege($1,$2,$3)", role, table, privilege
                    )


async def test_a_client_only_learns_about_itself(pool):
    """work_role answers about any account: calling it would reveal who works where."""
    async with pool.acquire() as conn:
        for role in ("anon", "authenticated"):
            for function, about_the_caller in (
                ("work_role(uuid,uuid,uuid)", False),
                ("agency_campaign_ids()", True),
                ("left_campaign_ids()", True),
                ("left_job_ids()", True),
            ):
                assert await conn.fetchval(
                    "select has_function_privilege($1,'public.'||$2,'EXECUTE')", role, function
                ) == (role == "authenticated" and about_the_caller), (role, function)
