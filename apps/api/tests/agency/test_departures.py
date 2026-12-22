"""What an agency keeps when one of its members leaves or deletes their account."""

from uuid import uuid4

import asyncpg
import pytest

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
