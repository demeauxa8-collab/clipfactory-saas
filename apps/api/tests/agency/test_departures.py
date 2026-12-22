"""What an agency keeps when one of its members leaves or deletes their account."""

from uuid import uuid4

import asyncpg
import pytest
from fastapi import HTTPException

from app.services import campaigns

from .helpers import headers

pytestmark = pytest.mark.asyncio


async def campaign_of(conn, org_id, user_id, client_id=None):
    """A campaign with one delivered clip, a brief and a client decision."""
    campaign = await conn.fetchval(
        "insert into campaigns(user_id,org_id,client_id,name) values($1,$2,$3,'Launch') "
        "returning id",
        user_id,
        org_id,
        client_id,
    )
    job = await conn.fetchval(
        "insert into jobs(user_id,campaign_id,source_url,target_clip_count,credits_estimated,"
        "status) values($1,$2,'https://youtu.be/source00003',1,1,'completed') returning id",
        user_id,
        campaign,
    )
    clip = await conn.fetchval(
        "insert into clips(user_id,job_id,idx,start_seconds,end_seconds,r2_key) "
        "values($1,$2,0,0,20,'clips/kept.mp4') returning id",
        user_id,
        job,
    )
    link = await conn.fetchval(
        "insert into review_links(org_id,scope,campaign_id,token_hash) "
        "values($1,'campaign',$2,$3) returning id",
        org_id,
        campaign,
        uuid4().hex * 2,
    )
    await conn.execute(
        "insert into clip_reviews(review_link_id,clip_id,reviewer_name,status) "
        "values($1,$2,'Client','approved')",
        link,
        clip,
    )
    await conn.execute(
        "insert into campaign_briefs(org_id,campaign_id,version,rules) values($1,$2,1,'{}')",
        org_id,
        campaign,
    )
    return campaign, clip


async def launchable(conn, user_id, campaign_id):
    """POST /jobs and POST /series admit whoever this function returns a campaign to."""
    try:
        found = await campaigns.get_campaign(
            conn, user_id=str(user_id), campaign_id=str(campaign_id)
        )
    except HTTPException as refused:
        assert refused.detail["code"] == "role_required"
        return False
    return found is not None


async def kept(conn, org_id):
    return await conn.fetchrow(
        """
        select (select count(*) from organizations where id=$1) as organizations,
        (select count(*) from clients where org_id=$1) as clients,
        (select count(*) from campaigns where org_id=$1) as campaigns,
        (select count(*) from clips c join jobs j on j.id=c.job_id
         join campaigns p on p.id=j.campaign_id where p.org_id=$1) as clips,
        (select count(*) from clip_reviews r join review_links l on l.id=r.review_link_id
         where l.org_id=$1) as decisions,
        (select count(*) from campaign_briefs where org_id=$1) as briefs
        """,
        org_id,
    )


@pytest.mark.parametrize("leaver", ["editor", "owner"])
async def test_deleting_an_account_keeps_the_agency_work(pool, accounts, leaver):
    org_id = accounts["org_id"]
    async with pool.acquire() as conn:
        client = await conn.fetchval(
            "insert into clients(org_id,name) values($1,'Sample') returning id", org_id
        )
        for role in ("owner", "editor"):
            await campaign_of(conn, org_id, accounts[role], client)
        before = await kept(conn, org_id)
        assert list(before) == [1, 1, 2, 2, 2, 2]

        await conn.execute("delete from auth.users where id=$1", accounts[leaver])

        assert await kept(conn, org_id) == before
        heir = accounts["admin"] if leaver == "owner" else accounts["owner"]
        assert (
            await conn.fetchval(
                "select user_id from organization_members where org_id=$1 and role='owner'", org_id
            )
            == heir
        )
        assert await conn.fetchval("select created_by from organizations where id=$1", org_id) == (
            heir
        )
        for table in ("campaigns", "jobs", "clips"):
            assert await conn.fetchval(f"select count(*) from {table} where user_id=$1", heir)
        assert not await conn.fetchval(
            "select count(*) from organizations where kind='personal' and created_by=$1",
            accounts[leaver],
        )


async def test_former_members_and_founders_can_delete_their_account(pool, accounts):
    org_id = accounts["org_id"]
    async with pool.acquire() as conn:
        await campaign_of(conn, org_id, accounts["editor"])
        await conn.execute(
            "update organization_members set role='owner' where org_id=$1 and user_id=$2",
            org_id,
            accounts["admin"],
        )
        await conn.execute(
            "update campaigns set user_id=$2 where org_id=$1", org_id, accounts["admin"]
        )
        for role in ("editor", "owner"):
            await conn.execute(
                "delete from organization_members where org_id=$1 and user_id=$2",
                org_id,
                accounts[role],
            )
            await conn.execute("delete from auth.users where id=$1", accounts[role])
        assert list(await kept(conn, org_id)) == [1, 0, 1, 1, 1, 1]


async def test_an_agency_without_a_successor_is_never_handed_over_silently(pool, accounts):
    org_id = accounts["org_id"]
    async with pool.acquire() as conn:
        campaign, _ = await campaign_of(conn, org_id, accounts["owner"])
        await conn.execute(
            "delete from organization_members where org_id=$1 and role='admin'", org_id
        )
        # Editors and viewers must not become owners because the founder left.
        with pytest.raises(asyncpg.RaiseError, match="Name another owner"):
            await conn.execute("delete from auth.users where id=$1", accounts["owner"])
        assert list(await kept(conn, org_id)) == [1, 0, 1, 1, 1, 1]

        await conn.execute(
            "delete from organization_members where org_id=$1 and user_id<>$2",
            org_id,
            accounts["owner"],
        )
        await conn.execute("delete from auth.users where id=$1", accounts["owner"])
        assert list(await kept(conn, org_id)) == [0, 0, 0, 0, 0, 0]
        assert not await conn.fetchval("select count(*) from campaigns where id=$1", campaign)


@pytest.mark.parametrize("change", ["removed", "viewer", "editor"])
async def test_only_working_members_keep_control_of_their_agency_campaigns(
    api, pool, accounts, change
):
    org_id, member = accounts["org_id"], accounts["editor"]
    async with pool.acquire() as conn:
        campaign, _ = await campaign_of(conn, org_id, member)
        personal = await conn.fetchval(
            "insert into campaigns(user_id,name) values($1,'Mine') returning id", member
        )
    url = f"/orgs/{org_id}/members/{member}"
    response = (
        await api.delete(url, headers=headers(accounts))
        if change == "removed"
        else await api.patch(url, headers=headers(accounts), json={"role": change})
    )
    assert response.status_code in {200, 204}, response.text

    keeps = change == "editor"
    async with pool.acquire() as conn:
        assert await launchable(conn, member, campaign) == keeps
        assert await conn.fetchval("select user_id from campaigns where id=$1", campaign) == (
            member if keeps else accounts["owner"]
        )
        assert await conn.fetchval("select user_id from campaigns where id=$1", personal) == member
        if not keeps:
            async with conn.transaction():
                await conn.execute("set local role authenticated")
                await conn.execute(
                    "select set_config('request.jwt.claim.sub',$1,true)", str(member)
                )
                deleted = await conn.execute("delete from campaigns where id=$1", campaign)
                assert deleted == "DELETE 0"
            assert list(await kept(conn, org_id)) == [1, 0, 1, 1, 1, 1]


async def test_an_owner_stepping_down_leaves_the_campaigns_to_another_owner(api, pool, accounts):
    org_id = accounts["org_id"]
    async with pool.acquire() as conn:
        campaign, _ = await campaign_of(conn, org_id, accounts["owner"])
    for member, role in (("admin", "owner"), ("owner", "viewer")):
        response = await api.patch(
            f"/orgs/{org_id}/members/{accounts[member]}",
            headers=headers(accounts),
            json={"role": role},
        )
        assert response.status_code == 200, response.text
    async with pool.acquire() as conn:
        assert (
            await conn.fetchval("select user_id from campaigns where id=$1", campaign)
            == accounts["admin"]
        )


async def test_an_editor_cannot_take_a_campaign_out_of_the_agency(pool, accounts):
    async with pool.acquire() as conn:
        campaign = await conn.fetchval(
            "insert into campaigns(user_id,org_id,name) values($1,$2,'Launch') returning id",
            accounts["editor"],
            accounts["org_id"],
        )
        personal = await conn.fetchval(
            "select id from organizations where kind='personal' and created_by=$1",
            accounts["editor"],
        )

        async def edit(sql, *args):
            async with conn.transaction():
                await conn.execute("set local role authenticated")
                await conn.execute(
                    "select set_config('request.jwt.claim.sub',$1,true)", str(accounts["editor"])
                )
                return await conn.execute(sql, *args)

        assert await edit("update campaigns set name='Launch 2' where id=$1", campaign) == (
            "UPDATE 1"
        )
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await edit("update campaigns set org_id=$2 where id=$1", campaign, personal)
        assert (
            await conn.fetchval("select org_id from campaigns where id=$1", campaign)
            == accounts["org_id"]
        )
