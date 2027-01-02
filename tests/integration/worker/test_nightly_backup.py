"""The nightly copy, for real: a base is copied, somebody wrecks it, and the copy is put back.

The tool runs as on the production Mac, in its own process, with the pg_dump of PostgreSQL. Only
launchd pretends: no service of the machine that runs this test is ever stopped.
"""

import asyncio
import os
import shutil
import sys
import time
from pathlib import Path
from uuid import uuid4

import pytest
import pytest_asyncio

pytestmark = pytest.mark.asyncio

TOOL = Path(__file__).resolve().parents[3] / "ops/macos/nightly_backup.py"
LAUNCHCTL = """#!/bin/bash
echo "$@" >> "$(dirname "$0")/asked"
name=${@: -1}; name=${name##*/}; name=${name%.plist}
case $1 in
  print) test -e "$(dirname "$0")/$name.on" ;;
  bootout) rm "$(dirname "$0")/$name.on" ;;
  bootstrap) touch "$(dirname "$0")/$name.on" ;;
esac
"""
KEPT = """
select (select sum(delta) from credit_ledger where user_id = $1) as balance,
       (select count(*) from jobs where user_id = $1) as videos,
       (select stripe_customer_id from profiles where user_id = $1) as at_stripe,
       (select trial_granted_at is not null from profiles where user_id = $1) as tried
"""


async def said_by(*command, **more):
    ran = await asyncio.create_subprocess_exec(
        *map(str, command), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT, **more
    )
    out, _ = await asyncio.wait_for(ran.communicate(), 60)
    return ran.returncode, out.decode()


async def tools_of_postgres(server):
    """The folder of a pg_dump able to copy this server. CF_PG names it: then it has to be able."""
    named = os.environ.get("CF_PG")
    folder = Path(named or os.path.dirname(shutil.which("pg_dump") or "/nowhere/pg_dump"))
    if not named and not (folder / "pg_dump").exists():
        pytest.skip("Set CF_PG to the folder of pg_dump")
    _, version = await said_by(folder / "pg_dump", "--version")
    if int(version.split(")")[1].split(".")[0]) < server:
        assert not named, f"{version.strip()} cannot copy a base of version {server}"
        pytest.skip(f"pg_dump is older than the server ({server})")
    return folder


@pytest_asyncio.fixture
async def copy_tool(db_pool, tmp_path):
    async with db_pool.acquire() as conn:
        tools = await tools_of_postgres(conn.get_server_version().major)
        name = await conn.fetchval("select current_database()")
        await conn.execute("create table auth.identities (id uuid primary key, user_id uuid"
                           " not null references auth.users (id) on delete cascade, identity_data jsonb)")
    settings = tmp_path / "repo/apps/api/.env"
    settings.parent.mkdir(parents=True)
    server = os.environ["CLIPFACTORY_TEST_DATABASE_URL"].rpartition("/")[0]
    settings.write_text(f"DATABASE_URL={server}/{name}\n")
    services = tmp_path / "bin"
    services.mkdir()
    (services / "launchctl").write_text(LAUNCHCTL)
    (services / "launchctl").chmod(0o755)
    for service in ("com.clipfactory.api", "com.clipfactory.worker"):
        (services / f"{service}.on").touch()
    env = {**os.environ, "PATH": f"{services}:{os.environ['PATH']}", "CF_PG": str(tools),
           "CF_REPO": str(tmp_path / "repo"), "CF_STATE": str(tmp_path / "state")}

    async def run(*words):
        return await said_by(sys.executable, TOOL, *words, env=env)

    def asked():
        log = services / "asked"
        lines = log.read_text().splitlines() if log.exists() else []
        return [line.split()[0] for line in lines if not line.startswith("print")]

    run.folder = tmp_path / "state/backups"
    run.copies = lambda: sorted(path.name for path in run.folder.glob("*.dump"))
    run.asked = asked
    run.alive = lambda: len(list(services.glob("*.on")))
    return run


async def customer(conn, at_stripe=None, credits=0, videos=0):
    person = uuid4()
    await conn.execute("insert into auth.users (id, email) values ($1, $2)",
                       person, f"{person}@example.com")
    await conn.execute("insert into auth.identities values ($1, $2)", uuid4(), person)
    await conn.execute("update profiles set stripe_customer_id = $2 where user_id = $1",
                       person, at_stripe)
    if credits:
        await change(conn, person, credits)
    campaign = await conn.fetchval(
        "insert into campaigns (user_id, name) values ($1, 'Essai') returning id", person)
    for _ in range(videos):
        await conn.execute(
            """insert into jobs (user_id, campaign_id, source_url, target_clip_count,
                                 credits_estimated)
               values ($1, $2, 'https://youtu.be/abcdefghijk', 1, 1)""", person, campaign)
    return person


async def change(conn, person, delta):
    await conn.execute("insert into credit_ledger (user_id, delta, reason)"
                       " values ($1, $2, 'manual_adjustment')", person, delta)


async def test_the_copy_gives_back_what_was_lost_and_keeps_who_came_since(db_pool, copy_tool):
    async with db_pool.acquire() as conn:
        paying = await customer(conn, "cus_paying", credits=12, videos=2)
        gone, hesitant = await customer(conn, videos=1), await customer(conn)
        # A name is whatever somebody types: it goes back as a name, and is never read as an order.
        await conn.execute(
            "update auth.identities set identity_data = jsonb_build_object('full_name', $1::text)",
            "COPY auth.users (id) FROM stdin; drop table profiles; COPY auth.users (")
        before = [dict(await conn.fetchrow(KEPT, person)) for person in (paying, gone)]
        code, said = await copy_tool()
        assert code == 0, said
        [night] = copy_tool.copies()

        # The morning goes on, then somebody wrecks the base.
        since = await customer(conn, "cus_since", credits=36, videos=1)
        await conn.execute("update profiles set trial_granted_at = now() where user_id = $1", since)
        await conn.execute("update profiles set stripe_customer_id = 'cus_hesitant'"
                           " where user_id = $1", hesitant)
        await conn.execute("delete from jobs")
        await conn.execute("delete from auth.users where id = $1", gone)
        await change(conn, paying, -12)

        code, said = await copy_tool("restore", night)
        assert code == 0 and "rien n'a été touché" in said, said
        assert (await conn.fetchrow(KEPT, paying))["balance"] == 0

        # However old, the copy being put back is not cleared away on the way.
        os.utime(copy_tool.folder / night, (time.time() - 40 * 86400,) * 2)
        code, said = await copy_tool("restore", night, "--write")
        assert code == 0, said
        assert [dict(await conn.fetchrow(KEPT, person)) for person in (paying, gone)] == before
        # Who came since keeps the account and gets a trial again. Whoever paid since keeps the
        # number under which Stripe knows them: what they bought comes back with it.
        assert dict(await conn.fetchrow(KEPT, since)) == {
            "balance": None, "videos": 0, "at_stripe": "cus_since", "tried": False}
        assert (await conn.fetchrow(KEPT, hesitant))["at_stripe"] == "cus_hesitant"

    # Both services were stopped while it wrote, and both are back.
    assert copy_tool.asked() == ["bootout"] * 2 + ["bootstrap"] * 2 and copy_tool.alive() == 2
    # And the wrecked base was kept too, under another name.
    assert [name.partition("-2")[0] for name in copy_tool.copies()] == [
        "before-restore", "clipfactory"]


async def test_a_copy_of_another_version_is_refused_and_nothing_moves(db_pool, copy_tool):
    async with db_pool.acquire() as conn:
        paying = await customer(conn, "cus_paying", credits=12)
        assert (await copy_tool())[0] == 0
        [night] = copy_tool.copies()
        await conn.execute("alter table jobs add column of_tomorrow text")
        await change(conn, paying, -12)
        code, said = await copy_tool("restore", night, "--write")
        assert code != 0 and "vient d'une autre version de la base (public.jobs)" in said, said
        assert (await conn.fetchrow(KEPT, paying))["balance"] == 0
    assert copy_tool.copies() == [night] and copy_tool.asked() == []


async def test_a_row_that_would_lose_what_it_belongs_to_stops_everything(db_pool, copy_tool):
    async with db_pool.acquire() as conn:
        paying = await customer(conn, "cus_paying", credits=12)
        assert (await copy_tool())[0] == 0
        [night] = copy_tool.copies()
        # A table that did not exist at night, and what it says of a video made since.
        since = await customer(conn, videos=1)
        await conn.execute("create table of_today (job_id uuid not null references jobs (id))")
        await conn.execute("insert into of_today select id from jobs where user_id = $1", since)
        await change(conn, paying, -12)
        code, said = await copy_tool("restore", night, "--write")
        assert code != 0 and "1 lignes de public.of_today sans leur public.jobs" in said, said
        assert (await conn.fetchrow(KEPT, paying))["balance"] == 0
        assert (await conn.fetchrow(KEPT, since))["videos"] == 1
    assert copy_tool.alive() == 2
