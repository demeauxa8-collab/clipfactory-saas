"""Scratch-only migration harness. Refuses any non-local or non-test DSN."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from urllib.parse import urlsplit

import asyncpg

ROOT = Path(__file__).resolve().parents[3]
MIGRATION = ROOT / "db/migrations/20261222090000_niche_research.sql"


def scratch_dsn() -> str:
    dsn = os.environ["CLIPFACTORY_TEST_DATABASE_URL"]
    parsed = urlsplit(dsn)
    if (
        parsed.hostname not in ("127.0.0.1", "localhost")
        or parsed.port != 55434
        or parsed.path != "/cf_niche_test"
    ):
        raise RuntimeError("Refusing non-scratch database; expected localhost:55434/cf_niche_test")
    return dsn


async def reset_scratch() -> None:
    conn = await asyncpg.connect(scratch_dsn())
    try:
        await conn.execute("""
            drop schema if exists public cascade;
            drop schema if exists auth cascade;
            create schema public;
            create schema auth;
            do $$ begin
              if not exists(select 1 from pg_roles where rolname = 'anon') then
                create role anon nologin;
              end if;
              if not exists(select 1 from pg_roles where rolname = 'authenticated') then
                create role authenticated nologin;
              end if;
              if not exists(select 1 from pg_roles where rolname = 'service_role') then
                create role service_role nologin bypassrls;
              end if;
            end $$;
            create table auth.users(id uuid primary key, email text);
            create function auth.uid() returns uuid language sql stable as $$
                select nullif(current_setting('request.jwt.claim.sub', true), '')::uuid
            $$;
            grant usage on schema public, auth to anon, authenticated, service_role;
            grant execute on function auth.uid() to anon, authenticated, service_role;
            alter default privileges in schema public grant select on tables to authenticated;
        """)
        for path in sorted((ROOT / "db/migrations").glob("*.sql")):
            async with conn.transaction():
                await conn.execute(path.read_text())
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(reset_scratch())
