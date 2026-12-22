"""An invitation can be taken back or sent again, and the agency keeps the trace."""

import asyncio
from uuid import uuid4

import pytest

from .helpers import headers

pytestmark = pytest.mark.asyncio

GUEST = {"X-Test-Role": "foreign"}


@pytest.fixture
def team(api, accounts):
    """The invitations of the agency, as one of its members manages them."""

    async def call(method, path="", *, who="owner", json=None):
        url = f"/orgs/{accounts['org_id']}/invites{path}"
        return await api.request(method, url, headers=headers(accounts, who), json=json)

    return call


async def send(team, *, who="owner", role="editor", email="foreign@example.test"):
    response = await team("POST", who=who, json={"email": email, "role": role})
    assert response.status_code == 201, response.text
    return response.json()


async def accept(api, token):
    return await api.post(f"/invites/{token}/accept", headers=GUEST)


def refusal(response):
    return response.status_code, response.json()["detail"]["code"]


async def test_a_canceled_invitation_is_dead_at_once(api, team):
    invite = await send(team)
    for _ in range(2):  # A second click changes nothing and leaves no second trace.
        assert (await team("DELETE", f"/{invite['id']}")).status_code == 204
    assert refusal(await accept(api, invite["token"])) == (404, "invite_not_found")
    assert refusal(await team("POST", f"/{invite['id']}/resend")) == (409, "invite_canceled")
    [listed] = (await team("GET")).json()
    assert listed["status"] == "canceled"
    assert [event["kind"] for event in listed["history"]] == ["sent", "canceled"]
    # The address is free again.
    assert (await accept(api, (await send(team))["token"])).status_code == 200


async def test_sending_again_replaces_the_link(api, pool, team):
    first = await send(team)
    async with pool.acquire() as conn:
        await conn.execute("update organization_invites set expires_at=now()-interval '1 second'")
    assert (await team("GET")).json()[0]["status"] == "expired"
    response = await team("POST", f"/{first['id']}/resend")
    assert response.status_code == 200, response.text
    second = response.json()
    assert set(second) == set(first) and second["id"] == first["id"]
    assert second["token"] != first["token"] and second["invite_url"].endswith(second["token"])
    assert (await team("GET")).json()[0]["status"] == "pending"
    # A link that still worked dies the same way.
    third = (await team("POST", f"/{first['id']}/resend")).json()
    for token in (first["token"], second["token"]):
        assert refusal(await accept(api, token)) == (404, "invite_not_found")
    assert (await accept(api, third["token"])).status_code == 200


async def test_sending_again_saves_the_invitation_of_someone_who_left(api, accounts, team):
    invite = await send(team, who="admin")
    member = f"/orgs/{accounts['org_id']}/members/{accounts['admin']}"
    assert (await api.delete(member)).status_code == 204
    assert (await accept(api, invite["token"])).status_code == 404
    again = (await team("POST", f"/{invite['id']}/resend")).json()
    assert (await team("GET")).json()[0]["status"] == "pending"
    assert (await accept(api, again["token"])).status_code == 200


async def test_the_history_says_who_did_what(api, pool, accounts, team):
    async with pool.acquire() as conn:
        for name in ("owner", "admin", "foreign"):
            await conn.execute(
                "update profiles set full_name=$2 where user_id=$1", accounts[name], name.title()
            )
    invite = await send(team, who="admin")
    again = (await team("POST", f"/{invite['id']}/resend")).json()
    assert (await accept(api, again["token"])).status_code == 200
    other = await send(team, email="other@example.test", role="viewer")
    assert (await team("DELETE", f"/{other['id']}", who="admin")).status_code == 204

    response = await team("GET", who="admin")
    assert [(i["email"], i["role"], i["status"]) for i in response.json()] == [
        ("other@example.test", "viewer", "canceled"),
        ("foreign@example.test", "editor", "accepted"),
    ]
    assert [
        [(event["kind"], event["full_name"], event["user_id"]) for event in i["history"]]
        for i in response.json()
    ] == [
        [
            ("sent", "Owner", str(accounts["owner"])),
            ("canceled", "Admin", str(accounts["admin"])),
        ],
        [
            ("sent", "Admin", str(accounts["admin"])),
            ("resent", "Owner", str(accounts["owner"])),
            ("accepted", "Foreign", str(accounts["foreign"])),
        ],
    ]
    assert all(event["created_at"] for i in response.json() for event in i["history"])
    # The link is shown once, to the person who creates it.
    assert "token" not in response.text and again["token"] not in response.text
    async with pool.acquire() as conn:
        await conn.execute("delete from auth.users where id=$1", accounts["admin"])
    sent = (await team("GET")).json()[1]["history"][0]
    assert (sent["kind"], sent["user_id"], sent["full_name"]) == ("sent", None, None)


async def test_an_accepted_invitation_is_closed(api, team):
    invite = await send(team)
    assert (await accept(api, invite["token"])).status_code == 200
    for method, path in (("DELETE", ""), ("POST", "/resend")):
        answer = await team(method, f"/{invite['id']}{path}")
        assert refusal(answer) == (409, "invite_accepted")
    assert [e["kind"] for e in (await team("GET")).json()[0]["history"]] == ["sent", "accepted"]


async def test_one_open_invitation_per_address(api, pool, accounts, team):
    """With two links around, canceling one would leave the door open."""
    await send(team)
    twice = await team("POST", json={"email": "Foreign@Example.test", "role": "viewer"})
    assert refusal(twice) == (409, "invite_exists")
    async with pool.acquire() as conn:
        other_agency = await conn.fetchval(
            "insert into organizations(name,kind,created_by) values('Other','agency',$1) "
            "returning id",
            accounts["owner"],
        )
        await conn.execute(
            "insert into organization_members(org_id,user_id,role) values($1,$2,'owner')",
            other_agency,
            accounts["owner"],
        )
    elsewhere = await api.post(
        f"/orgs/{other_agency}/invites", json={"email": "foreign@example.test"}
    )
    assert elsewhere.status_code == 201, elsewhere.text


async def test_an_administrator_does_not_touch_the_invitation_of_another(team):
    invite = await send(team, role="admin")
    for method, path in (("DELETE", ""), ("POST", "/resend")):
        answer = await team(method, f"/{invite['id']}{path}", who="admin")
        assert refusal(answer) == (403, "owner_required")
    assert (await team("GET", who="admin")).json()[0]["status"] == "pending"
    assert (await team("DELETE", f"/{invite['id']}")).status_code == 204


async def test_an_invitation_is_only_reached_through_its_agency(api, pool, accounts, team):
    invite = await send(team)
    async with pool.acquire() as conn:
        mine = await conn.fetchval(
            "insert into organizations(name,kind,created_by) values('Mine','agency',$1) "
            "returning id",
            accounts["foreign"],
        )
        await conn.execute(
            "insert into organization_members(org_id,user_id,role) values($1,$2,'owner')",
            mine,
            accounts["foreign"],
        )
    for method, path in (("DELETE", ""), ("POST", "/resend")):
        url = f"/orgs/{mine}/invites/{invite['id']}{path}"
        assert refusal(await api.request(method, url, headers=GUEST)) == (404, "invite_not_found")
        assert refusal(await team(method, f"/{uuid4()}{path}")) == (404, "invite_not_found")
    assert (await api.get(f"/orgs/{mine}/invites", headers=GUEST)).json() == []
    assert (await accept(api, invite["token"])).status_code == 200


@pytest.mark.parametrize("sender", ["present", "removed", "demoted", "account deleted"])
@pytest.mark.parametrize("state", ["open", "expired", "canceled"])
async def test_pending_means_that_the_link_works(api, pool, accounts, team, sender, state):
    invite = await send(team, who="admin")
    member = f"/orgs/{accounts['org_id']}/members/{accounts['admin']}"
    if state == "canceled":
        await team("DELETE", f"/{invite['id']}")
    if sender == "removed":
        assert (await api.delete(member)).status_code == 204
    elif sender == "demoted":
        assert (await api.patch(member, json={"role": "editor"})).status_code == 200
    async with pool.acquire() as conn:
        if sender == "account deleted":
            await conn.execute("delete from auth.users where id=$1", accounts["admin"])
        if state == "expired":
            await conn.execute("update organization_invites set expires_at=now()")
    status = (await team("GET")).json()[0]["status"]
    works = state == "open" and sender == "present"
    assert status == ("canceled" if state == "canceled" else "pending" if works else "expired")
    assert (await accept(api, invite["token"])).status_code == (200 if works else 404)


@pytest.mark.parametrize("change", ["cancel", "resend"])
async def test_accepting_and_changing_at_the_same_time(api, pool, accounts, team, change):
    for _ in range(5):
        invite = await send(team)
        method, path = ("DELETE", "") if change == "cancel" else ("POST", "/resend")
        accepted, changed = await asyncio.gather(
            accept(api, invite["token"]), team(method, f"/{invite['id']}{path}")
        )
        async with pool.acquire() as conn:
            joined = await conn.fetchval(
                "delete from organization_members where org_id=$1 and user_id=$2 returning true",
                accounts["org_id"],
                accounts["foreign"],
            )
        # One of the two wins, never both.
        if joined:
            assert accepted.status_code == 200
            assert refusal(changed) == (409, "invite_accepted")
        else:
            assert accepted.status_code == 404 and changed.is_success
            await team("DELETE", f"/{invite['id']}")
