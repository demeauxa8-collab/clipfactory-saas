"""Agency integration tests run only against a disposable loopback database."""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
from urllib.parse import urlparse, urlunparse
from uuid import uuid4

import asyncpg
import httpx
import pytest
import pytest_asyncio
from fastapi import Request

ROOT = Path(__file__).resolve().parents[4]
spec = importlib.util.spec_from_file_location(
    "agency_apply_schema", ROOT / "tests/integration/apply_schema.py"
)
schema = importlib.util.module_from_spec(spec)
spec.loader.exec_module(schema)

# Named one by one: other branches ship migrations on the same day.
AGENCY_MIGRATIONS = [
    ROOT / "db" / "migrations" / name
    for name in (
        "20261222130000_orgs_members.sql",
        "20261222130100_personal_orgs_backfill.sql",
        "20261222130200_clients_brand_kits.sql",
        "20261222130300_clip_library.sql",
        "20261222130400_review_links.sql",
        "20261222130500_campaign_briefs.sql",
        "20261222130600_agency_handover.sql",
        "20261222130700_agency_sharing.sql",
        "20261222130800_invite_history.sql",
    )
]


@pytest_asyncio.fixture
async def empty_pool():
    dsn = os.environ.get("CLIPFACTORY_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("Set a disposable local CLIPFACTORY_TEST_DATABASE_URL")
    parsed = urlparse(dsn)
    assert parsed.hostname in {"127.0.0.1", "localhost"} and parsed.path == "/clipfactory_test"
    admin = await asyncpg.connect(dsn)
    name = "clipfactory_test_agency_" + uuid4().hex
    await admin.execute(f'create database "{name}"')
    # No statement cache, as in app.db: production goes through a transaction pooler.
    test_pool = await asyncpg.create_pool(
        urlunparse(parsed._replace(path="/" + name)),
        min_size=1,
        max_size=5,
        statement_cache_size=0,
    )
    try:
        yield test_pool
    finally:
        await test_pool.close()
        await admin.execute(f'drop database "{name}" with (force)')
        await admin.close()


@pytest_asyncio.fixture
async def pool(empty_pool):
    async with empty_pool.acquire() as conn:
        await schema.apply_schema(conn)
    return empty_pool


@pytest_asyncio.fixture
async def accounts(pool):
    users = {role: uuid4() for role in ("owner", "admin", "editor", "viewer", "foreign")}
    async with pool.acquire() as conn:
        for role, uid in users.items():
            await conn.execute(
                "insert into auth.users(id,email) values ($1,$2)", uid, f"{role}@example.test"
            )
        org_id = await conn.fetchval(
            "insert into organizations(name,kind,created_by) "
            "values ('Workspace','agency',$1) returning id",
            users["owner"],
        )
        for role in ("owner", "admin", "editor", "viewer"):
            await conn.execute(
                "insert into organization_members values ($1,$2,$3,now())",
                org_id,
                users[role],
                role,
            )
    return {**users, "org_id": org_id}


@pytest_asyncio.fixture
async def api(pool, accounts, monkeypatch, tmp_path):
    from app import auth, db, settings
    from app.agency import organizations, reviews
    from app.agency.settings import get_agency_settings
    from app.routers import campaigns, clips, feedback, jobs, media, series
    from app.services import analytics, storage

    config = settings.Settings(
        _env_file=None,
        database_url="postgresql://127.0.0.1/unused",
        supabase_url="https://example.invalid",
        supabase_service_role_key="test",
        supabase_jwt_secret="test",
        stripe_secret_key="test",
        stripe_webhook_secret="test",
        stripe_starter_price_id="test",
        openai_api_key="test",
        anthropic_api_key="test",
        storage_backend="local",
        storage_local_dir=str(tmp_path),
        media_signing_secret="x" * 32,
        api_base_url="http://testserver",
    )
    # A test runner may have less free disk than production has to keep.
    monkeypatch.setenv("AGENCY_EXPORT_MIN_FREE_BYTES", "0")
    get_agency_settings.cache_clear()
    monkeypatch.setattr(settings, "get_settings", lambda: config)
    monkeypatch.setattr(storage, "get_settings", lambda: config)
    monkeypatch.setattr(media, "get_settings", lambda: config)
    monkeypatch.setattr(organizations, "get_settings", lambda: config)
    monkeypatch.setattr(reviews, "get_settings", lambda: config)
    monkeypatch.setattr(db, "get_pool", lambda: pool)
    # The routes that predate organizations hold their own reference to the pool.
    for module in (campaigns, clips, feedback, jobs, series):
        monkeypatch.setattr(module, "get_pool", lambda: pool)
    # No background task may outlive the test's database.
    monkeypatch.setattr(analytics, "fire_and_forget", lambda event: event.close())
    from app import main

    monkeypatch.setattr(main, "get_settings", lambda: config)
    monkeypatch.setattr(main, "_record_api_request", lambda *_: None)
    app = main.create_app()

    async def test_user(request: Request):
        role = request.headers.get("X-Test-Role", "owner")
        if role == "nobody":  # Signed out: the real check answers.
            return await auth.current_user(request)
        request.state.user_id = str(accounts[role])
        return auth.CurrentUser(str(accounts[role]), f"{role}@example.test", "authenticated")

    app.dependency_overrides[auth.current_user] = test_user
    from app.rate_limit import limiter

    limiter.reset()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        yield client
    limiter.reset()
    get_agency_settings.cache_clear()


@pytest_asyncio.fixture
async def library_data(pool, accounts):
    async with pool.acquire() as conn:
        client = await conn.fetchval(
            "insert into clients(org_id,name) values ($1,'Sample') returning id", accounts["org_id"]
        )
        campaign = await conn.fetchval(
            """
            insert into campaigns(user_id,org_id,client_id,name) values ($1,$2,$3,'Launch')
            returning id
            """,
            accounts["owner"],
            accounts["org_id"],
            client,
        )
        job = await conn.fetchval(
            """
            insert into jobs(user_id,campaign_id,source_url,target_clip_count,credits_estimated,
            status) values($1,$2,'https://youtu.be/source00001',3,1,'completed') returning id
            """,
            accounts["owner"],
            campaign,
        )
        clips = []
        for idx, score in enumerate((90, 90, None)):
            cid = await conn.fetchval(
                """
                insert into clips(user_id,job_id,idx,title,hook_text,start_seconds,end_seconds,
                rendered_duration_seconds,score_total,rationale,r2_key,transcript_excerpt)
                values($1,$2,$3,$4,'Listen',10,40,30,$5,'Clear explanation',$6,'Stored words')
                returning id
                """,
                accounts["owner"],
                job,
                idx,
                f"Clip {idx}",
                score,
                f"clips/{accounts['owner']}/{job}/attempt/{idx}.mp4",
            )
            clips.append(cid)
        foreign_job = await conn.fetchval(
            """
            insert into jobs(user_id,source_url,target_clip_count,credits_estimated,status)
            values($1,'https://youtu.be/source00002',1,1,'completed') returning id
            """,
            accounts["foreign"],
        )
        foreign_clip = await conn.fetchval(
            """
            insert into clips(user_id,job_id,idx,start_seconds,end_seconds,r2_key) values($1,$2,
            0,0,20,'foreign.mp4') returning id
            """,
            accounts["foreign"],
            foreign_job,
        )
    return {
        "campaign": campaign,
        "client": client,
        "job": job,
        "clips": clips,
        "foreign_clip": foreign_clip,
    }
