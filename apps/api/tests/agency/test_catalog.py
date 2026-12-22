from pathlib import Path
from uuid import uuid4

import asyncpg
import pytest

from .helpers import headers

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize("role", ["owner", "admin", "editor", "viewer", "foreign"])
async def test_catalog_crud_rights(api, accounts, role):
    h = headers(accounts, role)
    expected = 404 if role == "foreign" else 403 if role == "viewer" else 201
    for path in ("/clients", "/brand-kits", "/org-campaigns"):
        r = await api.post(path, headers=h, json={"name": "Sample"})
        assert r.status_code == expected, r.text
        read = await api.get(path, headers=h)
        assert read.status_code == (404 if role == "foreign" else 200)
        if r.status_code == 201:
            rid = r.json()["id"]
            if path == "/clients":
                assert (
                    await api.patch(path + "/" + rid, headers=h, json={"name": "Renamed"})
                ).status_code == 200
                assert (await api.get(path + "/" + rid, headers=h)).json()["name"] == "Renamed"
                assert (await api.delete(path + "/" + rid, headers=h)).status_code == 204
                assert (await api.get(path, headers=h)).json() == []
                assert len((await api.get(path + "?archived=true", headers=h)).json()) == 1
            elif path == "/brand-kits":
                assert (
                    await api.put(path + "/" + rid, headers=h, json={"name": "Renamed"})
                ).status_code == 200
                assert (await api.delete(path + "/" + rid, headers=h)).status_code == 204


async def test_campaign_associations_and_cross_org_ids(api, accounts):
    h = headers(accounts)
    client = (await api.post("/clients", headers=h, json={"name": "Sample"})).json()["id"]
    kit = (
        await api.post(
            "/brand-kits",
            headers=h,
            json={"name": "Brand", "client_id": client, "caption_theme": "proof_clean"},
        )
    ).json()["id"]
    r = await api.post(
        "/org-campaigns",
        headers=h,
        json={"name": "Launch", "client_id": client, "brand_kit_id": kit},
    )
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    assert (await api.delete("/brand-kits/" + kit, headers=h)).status_code == 409
    assert (
        await api.patch("/org-campaigns/" + cid, headers=h, json={"client_id": None})
    ).status_code == 422
    assert (
        await api.post("/brand-kits", headers=h, json={"name": "Brand", "client_id": str(uuid4())})
    ).status_code == 404
    for path in ("/clients/" + client, "/brand-kits/" + kit):
        assert (await api.get(path, headers=headers(accounts, "foreign"))).status_code == 404
        assert (await api.delete(path, headers=headers(accounts, "viewer"))).status_code == 403
    assert (
        await api.patch("/org-campaigns/" + cid, headers=headers(accounts, "foreign"), json={})
    ).status_code == 404
    assert (
        await api.patch("/org-campaigns/" + cid, headers=headers(accounts, "viewer"), json={})
    ).status_code == 403
    assert (
        await api.patch("/org-campaigns/" + cid, headers=h, json={"brand_kit_id": None})
    ).status_code == 200
    assert (await api.delete("/brand-kits/" + kit, headers=h)).status_code == 204


@pytest.mark.parametrize(
    "data",
    [
        {"caption_theme": "unknown"},
        {"font": "Comic Sans"},
        {"colors": ["red"]},
        {"safe_zone": {"bottom": 2}},
        {"name": " "},
        {"logo_position": "middle"},
        {"unexpected": True},
        {"logo_key": "logos/other/file.png"},
    ],
)
async def test_brand_validation(api, accounts, data):
    assert (
        await api.post("/brand-kits", headers=headers(accounts), json={"name": "Kit", **data})
    ).status_code == 422


async def test_legacy_defaults_idempotence_and_rls(pool, accounts):
    async with pool.acquire() as conn:
        cid = await conn.fetchval(
            "insert into campaigns(user_id,name) values ($1,'Solo') returning id", accounts["owner"]
        )
        personal = await conn.fetchval(
            "select id from organizations where kind='personal' and created_by=$1",
            accounts["owner"],
        )
        assert await conn.fetchval("select org_id from campaigns where id=$1", cid) == personal
        for _ in range(2):
            await conn.execute(
                Path("db/migrations/20261222020000_clients_brand_kits.sql").read_text()
            )
        assert (
            await conn.fetchval("select count(*) from pg_policies where tablename=$1", "campaigns")
            == 4
        )
        async with conn.transaction():
            await conn.execute("set local role authenticated")
            await conn.execute(
                "select set_config('request.jwt.claim.sub',$1,true)", str(accounts["viewer"])
            )
            assert await conn.fetchval("select count(*) from campaigns") == 0
            with pytest.raises(asyncpg.InsufficientPrivilegeError):
                async with conn.transaction():
                    await conn.execute(
                        "insert into clients(org_id,name) values ($1,'No')", accounts["org_id"]
                    )


async def test_catalog_boundaries(api, accounts):
    h = headers(accounts)
    assert (
        await api.post("/clients", headers=h, json={"name": "A", "notes": "a" * 5001})
    ).status_code == 422
    r = await api.post("/clients", headers=h, json={"name": "A"})
    cid = r.json()["id"]
    assert (await api.patch("/clients/" + cid, headers=h, json={"name": None})).status_code == 422
    assert (await api.get("/clients/" + str(uuid4()), headers=h)).status_code == 404
    assert (
        await api.put("/brand-kits/" + str(uuid4()), headers=h, json={"name": "A"})
    ).status_code == 404


async def test_client_archive_requires_timezone_and_supports_restore(api, accounts):
    h = headers(accounts)
    created = await api.post("/clients", headers=h, json={"name": "Sample"})
    path = "/clients/" + created.json()["id"]
    assert (
        await api.patch(path, headers=h, json={"archived_at": "2026-12-20T12:00:00"})
    ).status_code == 422
    archived = await api.patch(path, headers=h, json={"archived_at": "2026-12-20T12:00:00Z"})
    assert archived.status_code == 200 and archived.json()["archived_at"] is not None
    assert (await api.get("/clients", headers=h)).json() == []
    restored = await api.patch(path, headers=h, json={"archived_at": None})
    assert restored.status_code == 200 and restored.json()["archived_at"] is None
    assert len((await api.get("/clients", headers=h)).json()) == 1
