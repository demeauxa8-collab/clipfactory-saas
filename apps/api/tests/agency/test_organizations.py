from uuid import uuid4

import asyncpg
import pytest

from app.agency.access import active_organization

from .conftest import AGENCY_MIGRATIONS
from .helpers import headers

pytestmark = pytest.mark.asyncio


async def test_personal_backfill_trigger_and_idempotence(pool, accounts):
    async with pool.acquire() as conn:
        assert await conn.fetchval("select count(*) from organizations where kind='personal'") == 5
        org_id = await conn.fetchval(
            "select id from organizations where created_by=$1 and kind='personal'",
            accounts["owner"],
        )
        await conn.execute("delete from organizations where id=$1", org_id)
        for _ in range(2):
            for path in AGENCY_MIGRATIONS[:2]:
                await conn.execute(path.read_text())
        assert await conn.fetchval("select count(*) from organizations where kind='personal'") == 5
        assert (
            await conn.fetchval("select count(*) from organization_members where role='owner'") == 6
        )
        uid = uuid4()
        await conn.execute("insert into auth.users values ($1,'new@example.test')", uid)
        assert (
            await conn.fetchval("select count(*) from organizations where created_by=$1", uid) == 1
        )


async def test_orgs_create_list_get(api, accounts):
    r = await api.get("/orgs")
    assert r.status_code == 200 and len(r.json()) == 2
    r = await api.post("/orgs", json={"name": "Agency"})
    assert r.status_code == 201 and r.json()["role"] == "owner"
    r = await api.get("/orgs/" + r.json()["id"])
    assert r.status_code == 200 and len(r.json()["members"]) == 1
    assert (await api.post("/orgs", json={"name": " "})).status_code == 422
    assert (await api.post("/orgs", json={"name": "A", "kind": "personal"})).status_code == 422


@pytest.mark.parametrize("role", ["viewer", "editor", "admin", "owner", "foreign"])
async def test_invite_rights_and_foreign_get(api, accounts, role):
    url = f"/orgs/{accounts['org_id']}"
    response = await api.post(
        url + "/invites",
        headers=headers(accounts, role),
        json={"email": "foreign@example.test", "role": "viewer"},
    )
    assert response.status_code == (
        404 if role == "foreign" else 403 if role in {"viewer", "editor"} else 201
    )
    assert (await api.get(url, headers=headers(accounts, role))).status_code == (
        404 if role == "foreign" else 200
    )


async def test_invite_hashed_single_use_email_and_expiry(api, pool, accounts):
    url = f"/orgs/{accounts['org_id']}/invites"
    r = await api.post(url, json={"email": "FOREIGN@example.test", "role": "editor"})
    token = r.json()["token"]
    async with pool.acquire() as conn:
        stored = await conn.fetchval("select token_hash from organization_invites")
        assert len(stored) == 64 and token not in stored
    accept = f"/invites/{token}/accept"
    assert (await api.post(accept)).status_code == 404
    assert (await api.post(accept, headers={"X-Test-Role": "foreign"})).status_code == 200
    assert (await api.post(accept, headers={"X-Test-Role": "foreign"})).status_code == 404
    r = await api.post(url, json={"email": "viewer@example.test"})
    async with pool.acquire() as conn:
        await conn.execute("update organization_invites set expires_at=now()-interval '1 second'")
    assert (
        await api.post(f"/invites/{r.json()['token']}/accept", headers={"X-Test-Role": "viewer"})
    ).status_code == 404
    assert (await api.post("/invites/invalid/accept")).status_code == 404
    assert (await api.post(url, json={"email": "invalid"})).status_code == 422
    assert (
        await api.post(url, json={"email": "owner@example.test", "role": "owner"})
    ).status_code == 422


async def test_member_changes_owner_guards_and_removal(api, accounts):
    base = f"/orgs/{accounts['org_id']}/members/"
    assert (
        await api.patch(base + str(accounts["owner"]), json={"role": "editor"})
    ).status_code == 409
    assert (await api.delete(base + str(accounts["owner"]))).status_code == 409
    assert (
        await api.patch(
            base + str(accounts["owner"]),
            headers=headers(accounts, "admin"),
            json={"role": "viewer"},
        )
    ).status_code == 403
    assert (
        await api.patch(
            base + str(accounts["editor"]),
            headers=headers(accounts, "viewer"),
            json={"role": "viewer"},
        )
    ).status_code == 403
    assert (
        await api.delete(base + str(accounts["viewer"]), headers=headers(accounts, "foreign"))
    ).status_code == 404
    assert (await api.patch(base + str(uuid4()), json={"role": "viewer"})).status_code == 404
    assert (
        await api.patch(base + str(accounts["editor"]), json={"role": "owner"})
    ).status_code == 200
    assert (await api.delete(base + str(accounts["owner"]))).status_code == 204
    assert (await api.get(f"/orgs/{accounts['org_id']}")).status_code == 404


async def test_rls_read_only_membership_function(pool, accounts):
    async with pool.acquire() as conn, conn.transaction():
        await conn.execute("set local role authenticated")
        await conn.execute(
            "select set_config('request.jwt.claim.sub',$1,true)", str(accounts["viewer"])
        )
        assert await conn.fetchval("select count(*) from organizations") == 2
        assert await conn.fetchval("select is_org_member($1,'viewer')", accounts["org_id"])
        assert not await conn.fetchval("select is_org_member($1,'editor')", accounts["org_id"])
        assert not await conn.fetchval("select is_org_member($1,'unknown')", accounts["org_id"])
        for table in ["organization_invites", "organizations", "organization_members"]:
            assert not await conn.fetchval(
                "select has_table_privilege(current_user,$1,$2)", table, "INSERT"
            )
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            async with conn.transaction():
                await conn.fetch("select * from organization_invites")


async def test_active_org_default_and_header(api, pool, accounts):
    # Exercise the dependency on a test-only probe; the product gets it in step 2.
    import httpx
    from fastapi import Depends, FastAPI

    app = FastAPI()
    # Use the same user override as the integration client app.
    app.dependency_overrides = api._transport.app.dependency_overrides.copy()

    @app.get("/probe")
    async def probe(org=Depends(active_organization)):
        return {"id": str(org.org_id), "kind": org.kind}

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        assert (await client.get("/probe")).json()["kind"] == "personal"
        assert (await client.get("/probe", headers=headers(accounts))).json()["id"] == str(
            accounts["org_id"]
        )
        for org_id in ("invalid", str(uuid4())):
            assert (await client.get("/probe", headers={"X-Org-Id": org_id})).status_code == 404
        assert (await client.get("/probe", headers=headers(accounts, "foreign"))).status_code == 404


async def invite(api, accounts, sender, role):
    return await api.post(
        f"/orgs/{accounts['org_id']}/invites",
        headers=headers(accounts, sender),
        json={"email": "foreign@example.test", "role": role},
    )


async def test_only_an_owner_invites_an_administrator(api, accounts):
    refused = await invite(api, accounts, "admin", "admin")
    assert refused.status_code == 403, refused.text
    assert refused.json()["detail"]["code"] == "owner_required"
    assert (await invite(api, accounts, "admin", "editor")).status_code == 201
    assert (await invite(api, accounts, "owner", "admin")).status_code == 201


@pytest.mark.parametrize("departure", ["removed", "demoted", "account deleted"])
async def test_an_invitation_dies_with_the_rights_of_its_sender(api, pool, accounts, departure):
    token = (await invite(api, accounts, "admin", "editor")).json()["token"]
    member = f"/orgs/{accounts['org_id']}/members/{accounts['admin']}"
    if departure == "removed":
        assert (await api.delete(member, headers=headers(accounts))).status_code == 204
    elif departure == "demoted":
        response = await api.patch(member, headers=headers(accounts), json={"role": "editor"})
        assert response.status_code == 200
    else:
        async with pool.acquire() as conn:
            await conn.execute("delete from auth.users where id=$1", accounts["admin"])
    accept = await api.post(f"/invites/{token}/accept", headers={"X-Test-Role": "foreign"})
    assert accept.status_code == 404, accept.text

    token = (await invite(api, accounts, "owner", "editor")).json()["token"]
    accept = await api.post(f"/invites/{token}/accept", headers={"X-Test-Role": "foreign"})
    assert accept.status_code == 200, accept.text
