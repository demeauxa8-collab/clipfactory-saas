"""A member of an agency launches a video in a campaign a colleague created."""

from uuid import uuid4

import pytest
from app.pipeline import runner
from test_runner_delivery import offline_pipeline  # noqa: F401 -- used by name below

pytestmark = [pytest.mark.asyncio, pytest.mark.usefixtures("offline_pipeline")]


async def agency_job(pool, account, role):
    """A job of the test account, which has the plan and the credits, for their agency."""
    colleague = uuid4()
    async with pool.acquire() as conn:
        await conn.execute(
            "insert into auth.users(id,email) values($1,'colleague@example.com')", colleague
        )
        org = await conn.fetchval(
            "insert into organizations(name,kind,created_by) values('Agency','agency',$1) "
            "returning id",
            colleague,
        )
        members = [(org, colleague, "owner")] + ([(org, account[0], role)] if role else [])
        await conn.executemany(
            "insert into organization_members(org_id,user_id,role) values($1,$2,$3)", members
        )
        campaign = await conn.fetchval(
            "insert into campaigns(user_id,org_id,name,audience) values($1,$2,'Launch',"
            "'Restaurant owners') returning id",
            colleague,
            org,
        )
        return str(
            await conn.fetchval(
                """insert into jobs(user_id,campaign_id,source_url,target_clip_count,
                credits_estimated) values($1,$2,'https://youtu.be/test',2,1) returning id""",
                account[0],
                campaign,
            )
        )


@pytest.mark.parametrize("role", ["editor", "admin", "owner"])
async def test_a_colleagues_campaign_is_worked_on_and_paid_by_the_launcher(
    db_pool, account, monkeypatch, role
):
    fits = []
    select = runner._run_simple_path

    async def selection(ctx, *args, **kwargs):
        fits.append(ctx.campaign["audience"])
        return await select(ctx, *args, **kwargs)

    monkeypatch.setattr(runner, "_run_simple_path", selection)
    job_id = await agency_job(db_pool, account, role)
    await runner.run_job(db_pool, job_id)
    async with db_pool.acquire() as conn:
        job = await conn.fetchrow("select * from jobs where id=$1", job_id)
        assert job["status"] == "completed", job["error_message"]
        assert fits == ["Restaurant owners"]
        assert (
            await conn.fetchval(
                "select sum(delta) from credit_ledger where user_id=$1", account[0]
            )
            == 10 - job["credits_charged"]
        )


@pytest.mark.parametrize("role", ["viewer", None])
async def test_a_member_who_left_or_only_reads_is_refused_without_a_debit(
    db_pool, account, role
):
    job_id = await agency_job(db_pool, account, role)
    await runner.run_job(db_pool, job_id)
    async with db_pool.acquire() as conn:
        job = await conn.fetchrow("select status,error_code from jobs where id=$1", job_id)
        assert tuple(job) == ("failed", "campaign_not_found")
        assert await conn.fetchval("select sum(delta) from credit_ledger") == 10
