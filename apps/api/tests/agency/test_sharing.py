"""Colleagues share the work of the agency, and nothing else. The table is in test_rights.py."""

import json
from unittest.mock import AsyncMock

import asyncpg
import pytest

from app.services import jobs as jobs_svc

from .helpers import as_client, headers, produce, subscribe

pytestmark = pytest.mark.asyncio


def video(campaign):
    return {"campaign_id": str(campaign), "source_url": "https://youtu.be/source00001"}


async def test_work_outside_the_agency_stays_private(api, pool, accounts, tmp_path):
    async with pool.acquire() as conn:
        work = await produce(conn, tmp_path, creator=accounts["editor"], author=accounts["editor"])
        await subscribe(conn, accounts["owner"])
    for named in (headers(accounts), {"X-Test-Role": "owner"}):
        for path in (
            f"/jobs/{work.job}",
            f"/series/{work.series}",
            f"/clips/{work.clip}/download",
            f"/library/clips/{work.clip}",
        ):
            assert (await api.get(path, headers=named)).status_code == 404, path
        opinion = await api.post(
            f"/clips/{work.clip}/feedback", headers=named, json={"kind": "good"}
        )
        assert opinion.status_code == 404
        launched = await api.post("/jobs", headers=named, json=video(work.campaign))
        assert launched.json()["detail"]["code"] == "campaign_not_found"
        assert (await api.get("/library/videos", headers=named)).json()["items"] == []
    async with pool.acquire() as conn, as_client(conn, accounts["owner"]):
        for table in ("campaigns", "clip_series", "jobs", "clips"):
            assert not await conn.fetchval(f"select count(*) from {table}"), table


async def test_the_person_who_launches_a_video_pays_for_it(
    api, pool, accounts, tmp_path, monkeypatch
):
    monkeypatch.setattr(jobs_svc.queue_svc, "enqueue_job", AsyncMock())
    editor = headers(accounts, "editor")
    async with pool.acquire() as conn:
        work = await produce(
            conn,
            tmp_path,
            org_id=accounts["org_id"],
            creator=accounts["owner"],
            author=accounts["owner"],
        )
        await subscribe(conn, accounts["owner"])
    # The plan of the owner does not launch the videos of the team.
    refused = await api.post("/jobs", headers=editor, json=video(work.campaign))
    assert refused.json()["detail"]["code"] == "no_active_subscription"
    async with pool.acquire() as conn:
        await subscribe(conn, accounts["editor"])
    launched = await api.post("/jobs", headers=editor, json=video(work.campaign))
    assert launched.status_code == 201, launched.text
    async with pool.acquire() as conn:
        # The worker debits jobs.user_id.
        assert (
            await conn.fetchval("select user_id from jobs where id=$1", launched.json()["id"])
            == accounts["editor"]
        )


async def test_my_videos_are_mine_until_i_leave(api, pool, accounts, tmp_path):
    async with pool.acquire() as conn:
        agency, own = [
            await produce(
                conn,
                tmp_path,
                org_id=org_id,
                creator=accounts[creator],
                author=accounts["editor"],
            )
            for org_id, creator in ((accounts["org_id"], "owner"), (None, "editor"))
        ]
        # The first accounts have videos from before campaigns existed.
        loose = await conn.fetchval(
            "insert into jobs(user_id,source_url,target_clip_count,credits_estimated) "
            "values($1,'https://youtu.be/source00008',1,1) returning id",
            accounts["editor"],
        )

    async def mine(role):
        """From the API, then as the web app reads them."""
        response = await api.get("/jobs", headers={"X-Test-Role": role})
        async with pool.acquire() as conn, as_client(conn, accounts[role]):
            rows = await conn.fetch("select id from jobs where user_id=$1", accounts[role])
        listed = {job["id"] for job in response.json()}
        assert listed == {str(row["id"]) for row in rows}
        return listed

    assert await mine("editor") == {str(agency.job), str(own.job), str(loose)}
    assert await mine("owner") == set()
    member = f"/orgs/{accounts['org_id']}/members/{accounts['editor']}"
    assert (await api.delete(member, headers=headers(accounts))).status_code == 204
    assert await mine("editor") == {str(own.job), str(loose)}


async def test_my_clips_leave_with_my_videos_whatever_shows_me_my_clips(
    api, pool, accounts, tmp_path
):
    async with pool.acquire() as conn:
        agency, own = [
            await produce(
                conn,
                tmp_path,
                org_id=org_id,
                creator=accounts[creator],
                author=accounts["editor"],
            )
            for org_id, creator in ((accounts["org_id"], "owner"), (None, "editor"))
        ]
        # The rule that shows an author their clips belongs to another part of the product,
        # and it changes: here it stops looking at the video.
        await conn.execute(
            "drop policy clips_select_own on public.clips; "
            "create policy clips_select_own on public.clips for select "
            "using (auth.uid() = user_id)"
        )

    async def mine():
        async with pool.acquire() as conn, as_client(conn, accounts["editor"]):
            return {row["id"] for row in await conn.fetch("select id from clips")}

    assert await mine() == {agency.clip, own.clip}
    member = f"/orgs/{accounts['org_id']}/members/{accounts['editor']}"
    assert (await api.delete(member, headers=headers(accounts))).status_code == 204
    assert await mine() == {own.clip}


async def test_videos_are_listed_newest_first_whatever_their_state(
    api, pool, accounts, library_data, tmp_path
):
    async with pool.acquire() as conn:
        running = await produce(
            conn,
            tmp_path,
            org_id=accounts["org_id"],
            creator=accounts["owner"],
            author=accounts["admin"],
            status="rendering",
        )
        failed = await conn.fetchval(
            """
            insert into jobs(user_id,campaign_id,source_url,target_clip_count,credits_estimated,
            status,error_code) values($1,$2,'https://youtu.be/source00007',1,1,'failed',
            'download_failed') returning id
            """,
            accounts["editor"],
            running.campaign,
        )
        await conn.execute("update profiles set full_name='Inès' where user_id=$1", running.author)
    viewer = headers(accounts, "viewer")
    seen, params = [], {"limit": 1}
    while True:
        page = (await api.get("/library/videos", headers=viewer, params=params)).json()
        seen.extend(page["items"])
        if not page["next_after"]:
            break
        params["after"] = page["next_after"]
    assert [row["id"] for row in seen] == [
        str(failed),
        str(running.job),
        str(library_data["job"]),
    ]
    assert [row["status"] for row in seen] == ["failed", "rendering", "completed"]
    assert seen[0]["error_code"] == "download_failed"
    # Clips appear when the video is finished, not before.
    assert [row["clip_count"] for row in seen] == [0, 0, 3]
    assert seen[1]["launched_by"] == {"user_id": str(accounts["admin"]), "full_name": "Inès"}
    assert (await api.get(f"/library/clips/{running.clip}", headers=viewer)).status_code == 404
    assert (await api.get(f"/jobs/{running.job}", headers=viewer)).json()["clips"] == []
    async with pool.acquire() as conn, as_client(conn, accounts["viewer"]):
        assert await conn.fetchval("select count(*) from jobs where id=$1", running.job) == 1
        assert await conn.fetchval("select count(*) from clips where id=$1", running.clip) == 0

    only = {"campaign_id": str(library_data["campaign"])}
    page = (await api.get("/library/videos", headers=viewer, params=only)).json()
    assert [row["id"] for row in page["items"]] == [str(library_data["job"])]
    outsider = {"X-Test-Role": "foreign"}
    assert (await api.get("/library/videos", headers=outsider, params=only)).status_code == 404
    after = {"after": str(library_data["job"])}
    page = (await api.get("/library/videos", headers=outsider, params=after)).json()
    assert page["items"] == []


async def test_direct_access_keeps_opinions_personal_and_refuses_strangers(
    api, pool, accounts, library_data
):
    clip = library_data["clips"][0]
    path = f"/clips/{clip}/feedback"
    for role, kind in (("owner", "good"), ("viewer", "bad")):
        response = await api.post(path, headers=headers(accounts, role), json={"kind": kind})
        assert response.status_code == 201, response.text
    insert = "insert into campaign_feedback(clip_id,user_id,kind) values($1,$2,'bad')"
    async with pool.acquire() as conn:
        # Pages read "my vote" from this table: a colleague's must not pass for it.
        async with as_client(conn, accounts["viewer"]):
            votes = await conn.fetch("select user_id,kind from campaign_feedback")
            assert [tuple(vote) for vote in votes] == [(accounts["viewer"], "bad")]
        async with as_client(conn, accounts["editor"]):
            await conn.execute(insert, clip, accounts["editor"])
        # The team now reads the notes of a clip: nobody else may leave one there.
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            async with as_client(conn, accounts["foreign"]):
                await conn.execute(insert, clip, accounts["foreign"])


async def test_only_a_personal_campaign_can_be_deleted_directly(pool, accounts, tmp_path):
    async with pool.acquire() as conn:
        for org_id, left in ((None, "DELETE 1"), (accounts["org_id"], "DELETE 0")):
            work = await produce(
                conn,
                tmp_path,
                org_id=org_id,
                creator=accounts["editor"],
                author=accounts["editor"],
            )
            async with as_client(conn, accounts["editor"]):
                assert (
                    await conn.execute("delete from campaigns where id=$1", work.campaign) == left
                )


async def test_direct_reads_can_use_an_index(pool, accounts):
    """The policies run on every page of every account, agency or not: with thousands of
    accounts, a rule that has to look at each row would slow all of them down."""
    async with pool.acquire() as conn:
        await conn.execute(
            """
            insert into campaigns(user_id,org_id,name)
            select $1,$2,'Theirs' from generate_series(1,300)
            """,
            accounts["owner"],
            accounts["org_id"],
        )
        await conn.execute("""
            with series as (
              insert into clip_series(user_id,campaign_id) select user_id,id from campaigns
            ), videos as (
              insert into jobs(user_id,campaign_id,source_url,target_clip_count,
              credits_estimated,status)
              select user_id,id,'https://youtu.be/source00001',1,1,'completed' from campaigns
              returning id,user_id
            )
            insert into clips(user_id,job_id,idx,start_seconds,end_seconds,r2_key)
            select user_id,id,0,0,20,'clips/theirs.mp4' from videos
            """)
        async with as_client(conn, accounts["foreign"]):
            await conn.execute("set local enable_seqscan=off")
            for table in ("campaigns", "clip_series", "jobs", "clips"):
                plan = json.loads(
                    await conn.fetchval(f"explain (analyze,format json) select id from {table}")
                )[0]["Plan"]
                assert plan["Actual Rows"] == 0 and discarded(plan) < 10, (table, plan)


def discarded(plan):
    own = sum(plan.get(key, 0) for key in ("Rows Removed by Filter", "Rows Removed by Join Filter"))
    return own + sum(discarded(child) for child in plan.get("Plans", []))
