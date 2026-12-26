"""Apply the repository schema to a disposable local PostgreSQL database.

Used by the per-test fixture in ``conftest.py`` and, as a script, to prepare the
shared ``clipfactory_test`` database that ``apps/api/tests/test_series_postgres.py``
expects. Supabase roles, ``auth.uid()`` and the rights of the role that plays migrations
are simulated. Refuses any non-local DSN.
"""

from __future__ import annotations

import asyncio
import os
import sys
from collections.abc import Iterable
from pathlib import Path
from urllib.parse import urlparse

import asyncpg

ROOT = Path(__file__).resolve().parents[2]
# Who plays migrations on Supabase: it owns what they create, and on auth.users it may
# only read, write and add triggers. A superuser would hide a file that needs more.
OWNER = "clipfactory_owner"


def migrations() -> list[Path]:
    return sorted((ROOT / "db" / "migrations").glob("*.sql"))


async def apply_schema(conn: asyncpg.Connection, *, before: str | None = None) -> None:
    """Every migration, or those that come ``before`` one, to test it on existing data."""
    for role in ("anon", "authenticated", "service_role", OWNER):
        if not await conn.fetchval("select 1 from pg_roles where rolname = $1", role):
            await conn.execute(f'create role "{role}"')
    database = await conn.fetchval("select current_database()")
    await conn.execute(f"""
        create schema auth;
        create table auth.users (id uuid primary key, email text, email_confirmed_at timestamptz);
        create function auth.uid() returns uuid language sql stable as
          $$ select nullif(current_setting('request.jwt.claim.sub', true), '')::uuid $$;
        grant usage on schema public, auth to anon, authenticated, service_role, {OWNER};
        grant create on database "{database}" to {OWNER};
        grant create on schema public to {OWNER};
        grant all on auth.users to {OWNER};
        alter default privileges for role {OWNER} in schema public grant all on tables
          to anon, authenticated, service_role;
        alter default privileges for role {OWNER} in schema public grant all on sequences
          to anon, authenticated, service_role;
        alter default privileges for role {OWNER} in schema public grant all on functions
          to anon, authenticated, service_role;
    """)
    await play_migrations(conn, [m for m in migrations() if before is None or m.name < before])


async def play_migrations(conn: asyncpg.Connection, files: Iterable[Path]) -> None:
    await conn.execute(f"set role {OWNER}")
    try:
        for migration in files:
            sql = migration.read_text()
            if os.environ.get("CLIPFACTORY_TEST_BUILTIN_UUID") == "1":
                # Optional runtime without contrib extensions. This affects baseline
                # UUID generation only; CI runs full PostgreSQL and every file verbatim.
                sql = sql.replace(
                    'create extension if not exists "uuid-ossp";',
                    "create function uuid_generate_v4() returns uuid "
                    "language sql volatile as $$ select gen_random_uuid() $$;",
                )
                sql = sql.replace('create extension if not exists "pgcrypto";', "")
            await conn.execute(sql)
    except asyncpg.PostgresError:
        await conn.execute("rollback")  # a file may have opened its own transaction
        raise
    finally:
        await conn.execute("reset role")


async def _main() -> None:
    dsn = os.environ["CLIPFACTORY_TEST_DATABASE_URL"]
    parsed = urlparse(dsn)
    if parsed.hostname not in {"127.0.0.1", "localhost"} or parsed.path != "/clipfactory_test":
        sys.exit("Refusing: only a local clipfactory_test database may be migrated")
    conn = await asyncpg.connect(dsn)
    try:
        if await conn.fetchval("select to_regclass('public.jobs') is not null"):
            print("schema already applied")
            return
        await apply_schema(conn)
        print("schema applied")
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(_main())
