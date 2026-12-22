import asyncio
from dataclasses import fields
from uuid import uuid4

import asyncpg
import pytest

from app.auth import CurrentUser

from .conftest import AGENCY_MIGRATIONS
from .helpers import headers

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize("role", ["viewer", "editor", "admin", "owner"])
async def test_foreign_references_are_hidden_for_every_role(
    api, pool, accounts, library_data, role
):
    async with pool.acquire() as conn:
        foreign_org = await conn.fetchval(
            "select id from organizations where kind='personal' and created_by=$1",
            accounts["foreign"],
        )
        client = await conn.fetchval(
            "insert into clients(org_id,name) values($1,'Sample') returning id", foreign_org
        )
        kit = await conn.fetchval(
            "insert into brand_kits(org_id,name) values($1,'Brand') returning id", foreign_org
        )
        campaign = await conn.fetchval(
            "insert into campaigns(user_id,name) values($1,'Other') returning id",
            accounts["foreign"],
        )
        job = await conn.fetchval(
            """insert into jobs(user_id,campaign_id,source_url,target_clip_count,credits_estimated)
            values($1,$2,'https://youtu.be/source00003',1,1) returning id""",
            accounts["foreign"],
            campaign,
        )
    for path, body in (
        ("/brand-kits", {"name": "Brand", "client_id": str(client)}),
        ("/org-campaigns", {"name": "Campaign", "client_id": str(client)}),
        ("/org-campaigns", {"name": "Campaign", "brand_kit_id": str(kit)}),
        ("/review-links", {"campaign_id": str(campaign)}),
        ("/review-links", {"scope": "job", "job_id": str(job)}),
        (
            "/library/clips/bulk",
            {
                "clip_ids": [str(library_data["clips"][0])],
                "assignee_user_id": str(accounts["foreign"]),
            },
        ),
    ):
        response = await api.post(path, headers=headers(accounts, role), json=body)
        assert response.status_code == 404, (path, response.text)
    member = f"/orgs/{accounts['org_id']}/members/{accounts['foreign']}"
    assert (
        await api.patch(member, headers=headers(accounts, role), json={"role": "viewer"})
    ).status_code == 404
    assert (await api.delete(member, headers=headers(accounts, role))).status_code == 404


async def test_a_browser_may_name_the_organization_and_replace_a_brief(api):
    response = await api.options(
        f"/campaigns/{uuid4()}/brief",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "PUT",
            "Access-Control-Request-Headers": "authorization,x-org-id",
        },
    )
    assert response.status_code == 200, response.text


async def test_unfinished_job_clips_are_hidden_on_every_agency_surface(
    api, pool, accounts, library_data
):
    from app.agency.exports import process_next_export

    h = headers(accounts)
    campaign = str(library_data["campaign"])
    clip = str(library_data["clips"][0])
    link = (await api.post("/review-links", headers=h, json={"campaign_id": campaign})).json()
    export = (await api.post("/library/exports", headers=h, json={"clip_ids": [clip]})).json()
    async with pool.acquire() as conn:
        await conn.execute("update jobs set status='rendering' where id=$1", library_data["job"])
    assert (await api.get("/library/clips", headers=h)).json()["items"] == []
    for path in (f"/library/clips/{clip}/history", f"/clips/{clip}/compliance"):
        assert (await api.get(path, headers=h)).status_code == 404
    for path, body in (
        ("/library/clips/bulk", {"clip_ids": [clip], "workflow_status": "approved"}),
        ("/library/exports", {"clip_ids": [clip]}),
        (
            f"/public/review/{link['token']}/clips/{clip}",
            {"reviewer_name": "Reviewer", "status": "approved"},
        ),
    ):
        assert (await api.post(path, headers=h, json=body)).status_code == 404
    assert (await api.get(f"/public/review/{link['token']}")).json()["clips"] == []
    report = (await api.get(f"/campaigns/{campaign}/report", headers=h)).json()
    assert report["clips_total"] == 0 and report["clips"] == []
    dashboard = (await api.get(f"/campaigns/{campaign}/dashboard", headers=h)).json()
    assert sum(dashboard["workflow_status"].values()) == 0
    assert await process_next_export(pool)
    assert (await api.get(f"/library/exports/{export['id']}", headers=h)).json()[
        "error_code"
    ] == "media_missing"


async def test_active_member_cannot_access_another_workspace_resources(
    api, pool, accounts, library_data
):
    own = headers(accounts)
    client = (await api.post("/clients", headers=own, json={"name": "Sample"})).json()["id"]
    kit = (await api.post("/brand-kits", headers=own, json={"name": "Brand"})).json()["id"]
    link = (
        await api.post(
            "/review-links", headers=own, json={"campaign_id": str(library_data["campaign"])}
        )
    ).json()["id"]
    export = (
        await api.post(
            "/library/exports", headers=own, json={"clip_ids": [str(library_data["clips"][0])]}
        )
    ).json()["id"]
    async with pool.acquire() as conn:
        other = await conn.fetchval(
            """
            insert into organizations(created_by,kind,name) values($1,'agency','Other')
            returning id
            """,
            accounts["foreign"],
        )
        await conn.execute(
            "insert into organization_members(org_id,user_id,role) values($1,$2,'editor')",
            other,
            accounts["owner"],
        )
    h = {"X-Org-Id": str(other)}
    campaign = str(library_data["campaign"])
    clip = str(library_data["clips"][0])
    for path in (
        "/clients/" + client,
        "/brand-kits/" + kit,
        "/library/exports/" + export,
        "/library/clips/" + clip + "/history",
        "/clips/" + clip + "/compliance",
        "/campaigns/" + campaign + "/brief",
        "/campaigns/" + campaign + "/report",
        "/campaigns/" + campaign + "/dashboard",
        "/review-links?campaign_id=" + campaign,
    ):
        assert (await api.get(path, headers=h)).status_code == 404, path
    assert (await api.get("/library/clips", headers=h)).json()["items"] == []
    assert (await api.get("/org-campaigns", headers=h)).json() == []
    for path, body in (
        ("/library/clips/bulk", {"clip_ids": [clip], "workflow_status": "approved"}),
        ("/library/exports", {"clip_ids": [clip]}),
        ("/review-links", {"campaign_id": campaign}),
        ("/brand-kits", {"name": "Invalid", "client_id": client}),
        ("/org-campaigns", {"name": "Invalid", "brand_kit_id": kit}),
    ):
        assert (await api.post(path, headers=h, json=body)).status_code == 404, path
    assert (await api.delete("/review-links/" + link, headers=h)).status_code == 404
    assert (await api.delete("/clients/" + client, headers=h)).status_code == 404
    assert (
        await api.patch("/clients/" + client, headers=h, json={"notes": "No"})
    ).status_code == 404
    assert (await api.put("/brand-kits/" + kit, headers=h, json={"name": "No"})).status_code == 404
    assert (
        await api.put("/campaigns/" + campaign + "/brief", headers=h, json={"rules": {}})
    ).status_code == 404
    assert (await api.patch("/org-campaigns/" + campaign, headers=h, json={})).status_code == 404


async def test_migrations_replay_twice_preserve_legacy_contract(pool, accounts):
    async with pool.acquire() as conn:
        before = await conn.fetch("""
            select * from pg_policies where tablename in ('campaigns','clips','jobs','profiles')
            order by tablename,policyname
            """)
        handle = await conn.fetchval(
            "select pg_get_functiondef('public.handle_new_user()'::regprocedure)"
        )
        reasons = await conn.fetch("""
            select enumlabel from pg_enum where enumtypid='credit_reason'::regtype order by
            enumsortorder
            """)
        plans = await conn.fetch("select * from plan_definitions order by code")
        await conn.execute("alter table campaigns disable trigger campaigns_organization_defaults")
        cid = await conn.fetchval(
            "insert into campaigns(user_id,name) values($1,'Legacy') returning id",
            accounts["owner"],
        )
        await conn.execute("alter table campaigns enable trigger campaigns_organization_defaults")
        for _ in range(2):
            for path in AGENCY_MIGRATIONS:
                await conn.execute(path.read_text())
        assert before == await conn.fetch("""
            select * from pg_policies where tablename in ('campaigns','clips','jobs','profiles')
            order by tablename,policyname
            """)
        assert handle == await conn.fetchval(
            "select pg_get_functiondef('public.handle_new_user()'::regprocedure)"
        )
        assert plans == await conn.fetch("select * from plan_definitions order by code")
        assert reasons == await conn.fetch("""
            select enumlabel from pg_enum where enumtypid='credit_reason'::regtype order by
            enumsortorder
            """)
        assert (
            await conn.fetchval(
                """
                select o.created_by from campaigns c join organizations o on o.id=c.org_id where
                c.id=$1
                """,
                cid,
            )
            == accounts["owner"]
        )
        assert [f.name for f in fields(CurrentUser)] == ["user_id", "email", "role"]


async def test_concurrent_last_owner_changes(api, pool, accounts):
    async with pool.acquire() as conn:
        await conn.execute(
            "update organization_members set role='owner' where org_id=$1 and user_id=$2",
            accounts["org_id"],
            accounts["editor"],
        )
    base = f"/orgs/{accounts['org_id']}/members/"
    responses = await asyncio.gather(
        api.patch(base + str(accounts["owner"]), json={"role": "viewer"}),
        api.patch(
            base + str(accounts["editor"]),
            headers={"X-Test-Role": "editor"},
            json={"role": "viewer"},
        ),
    )
    assert sorted(r.status_code for r in responses) == [200, 409]


async def test_solo_api_keeps_original_shape_and_defaults(api, pool, accounts, monkeypatch):
    from app.routers import campaigns

    monkeypatch.setattr(campaigns, "get_pool", lambda: pool)

    # Avoid a background analytics task extending beyond this test's database lifetime.
    async def tracked(*_args, **_kwargs):
        return None

    monkeypatch.setattr(campaigns.analytics, "track_with_pool", tracked)
    r = await api.post("/campaigns", json={"name": "Solo"})
    assert r.status_code == 201, r.text
    assert set(r.json()) == {
        "id",
        "name",
        "audience",
        "niche",
        "tone",
        "goal",
        "avoid_topics",
        "example_hooks",
        "created_at",
    }
    async with pool.acquire() as conn:
        assert (
            await conn.fetchval(
                """
                select o.kind from campaigns c join organizations o on o.id=c.org_id where
                c.id=$1
                """,
                r.json()["id"],
            )
            == "personal"
        )
    assert len((await api.get("/campaigns")).json()) == 1


async def test_kit_client_invariant_in_database(pool, accounts):
    async with pool.acquire() as conn:
        client = await conn.fetchval(
            "insert into clients(org_id,name) values($1,'Client') returning id", accounts["org_id"]
        )
        kit = await conn.fetchval(
            "insert into brand_kits(org_id,name) values($1,'Brand') returning id",
            accounts["org_id"],
        )
        await conn.execute(
            "insert into campaigns(org_id,user_id,name,brand_kit_id) values($1,$2,'Launch',$3)",
            accounts["org_id"],
            accounts["owner"],
            kit,
        )
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute("update brand_kits set client_id=$2 where id=$1", kit, client)
