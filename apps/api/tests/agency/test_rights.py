"""docs/agency-rights.md, one test per cell.

The clip always comes from someone else's video, in a campaign someone else created.
The removed member is the exception: the video is their own, and it stays with the agency.
"""

from itertools import product
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import asyncpg
import pytest
import pytest_asyncio

from app.agency import exports
from app.services import jobs as jobs_svc

from .conftest import ROOT
from .helpers import as_client, produce, subscribe

pytestmark = pytest.mark.asyncio

VIDEO = b"rendered clip"


def error_code(response):
    detail = response.json()["detail"]
    return detail["code"] if isinstance(detail, dict) else detail


class Case:
    """One person, one action, and what the cell says about it."""

    def __init__(self, api, pool, accounts, work, person, cell):
        self.api, self.pool, self.accounts, self.work = api, pool, accounts, work
        self.person, self.cell = person, cell
        self.allowed = cell.startswith("oui")
        self.user_id = accounts.get(person.account)

    async def request(self, method, path, json=None, headers=None):
        return await self.api.request(method, path, json=json, headers=headers)

    def ways_in(self):
        """An agency is named by a header; someone outside also tries without it."""
        session = {"X-Test-Role": self.person.account or "nobody"}
        agency = {**session, "X-Org-Id": str(self.accounts["org_id"])}
        if self.person.home:
            return [session]
        return [agency] if self.person.inside else [agency, session]

    async def ask(self, method, path, json=None):
        for headers in self.ways_in():
            response = await self.request(method, path, json, headers)
            if self.allowed:
                assert response.is_success, (path, response.text)
            else:
                answer = (response.status_code, error_code(response))
                assert answer in self.person.refusals, (path, response.text)
        return response

    async def lists(self, path, item):
        found = False
        for headers in self.ways_in():
            response = await self.request("GET", path, headers=headers)
            if response.is_success:
                found = found or str(item) in {row["id"] for row in response.json()["items"]}
            else:
                assert (response.status_code, error_code(response)) in self.person.refusals
        assert found == self.allowed, path

    async def as_owner(self, method, path, json=None):
        """What the people in charge of the work see afterwards."""
        owner = self.person.account if self.person.home else "owner"
        headers = {"X-Test-Role": owner, "X-Org-Id": str(self.work.org)}
        response = await self.request(method, path, json, headers)
        assert response.is_success, (path, response.text)
        return response.json() if response.content else None

    async def as_owner_clip(self):
        return await self.as_owner("GET", f"/library/clips/{self.work.clip}")

    async def rows(self, sql, *args):
        async with self.pool.acquire() as conn:
            return await conn.fetch(sql, *args)

    async def direct(self, sql, *args):
        """The web app reads the tables itself, with the rights of the signed-in person."""
        async with self.pool.acquire() as conn, as_client(conn, self.user_id):
            return await conn.fetch(sql, *args)


async def see(case):
    work = case.work
    await case.lists("/library/clips", work.clip)
    await case.lists("/library/videos", work.job)
    detail = await case.ask("GET", f"/library/clips/{work.clip}")
    job = await case.ask("GET", f"/jobs/{work.job}")
    await case.ask("GET", f"/series/{work.series}")
    if case.allowed:
        assert detail.json()["launched_by"]["user_id"] == str(work.author)
        assert (await case.api.get(detail.json()["preview_url"])).content == VIDEO
        assert [clip["id"] for clip in job.json()["clips"]] == [str(work.clip)]
    for table, item in (
        ("campaigns", work.campaign),
        ("clip_series", work.series),
        ("jobs", work.job),
        ("clips", work.clip),
    ):
        rows = await case.direct(f"select id from {table} where id=$1", item)
        assert bool(rows) == case.allowed, table


async def comment(case):
    path = f"/clips/{case.work.clip}/feedback"
    await case.ask("POST", path, {"kind": "bad", "note": "The opening is slow"})
    notes = [
        (note["user_id"], note["kind"], note["note"])
        for note in (await case.as_owner_clip())["feedback"]
    ]
    assert notes == ([(str(case.user_id), "bad", "The opening is slow")] if case.allowed else [])


async def approve(case):
    await case.ask(
        "POST",
        "/library/clips/bulk",
        {"clip_ids": [str(case.work.clip)], "workflow_status": "approved"},
    )
    status = (await case.as_owner_clip())["workflow_status"]
    assert status == ("approved" if case.allowed else "new")


async def download(case):
    selection = {"clip_ids": [str(case.work.clip)]}
    # Someone else's archive counts too: its address must not reach a viewer.
    export = (await case.as_owner("POST", "/library/exports", selection))["id"]
    assert await exports.process_next_export(case.pool)
    clip = await case.ask("GET", f"/clips/{case.work.clip}/download")
    archive = await case.ask("GET", f"/library/exports/{export}")
    await case.ask("POST", "/library/exports", selection)
    if case.allowed:
        assert (await case.api.get(clip.json()["url"])).content == VIDEO
        assert (await case.api.get(archive.json()["url"])).status_code == 200


async def launch(case):
    campaign = str(case.work.campaign)
    source = "https://youtu.be/source0000"
    await case.ask("POST", "/jobs", {"campaign_id": campaign, "source_url": source + "1"})
    # One video at a time per account: finish the first before the series.
    await case.rows("update jobs set status='completed' returning id")
    await case.ask(
        "POST", "/series", {"campaign_id": campaign, "source_urls": [source + "2", source + "3"]}
    )
    launched = await case.rows(
        "select user_id from jobs where campaign_id=$1 and id<>$2",
        case.work.campaign,
        case.work.job,
    )
    assert [row["user_id"] for row in launched] == ([case.user_id] * 3 if case.allowed else [])


async def remove(case):
    work = case.work
    await case.ask(
        "POST",
        "/library/clips/bulk",
        {"clip_ids": [str(work.clip)], "workflow_status": "rejected"},
    )
    shown = (await case.api.get(f"/public/review/{work.token}")).json()["clips"]
    assert bool(shown) != case.allowed
    for path in (
        f"/review-links/{work.link}",
        f"/clients/{work.client}",
        f"/brand-kits/{work.kit}",
    ):
        await case.ask("DELETE", path)
    review = await case.api.get(f"/public/review/{work.token}")
    assert (review.status_code == 404) == case.allowed
    if not case.person.home:
        # For good is for nobody: not even the owner, who created this campaign.
        for table, item in (("clips", work.clip), ("jobs", work.job), ("campaigns", work.campaign)):
            try:
                gone = await case.direct(f"delete from {table} where id=$1 returning id", item)
            except asyncpg.InsufficientPrivilegeError:
                gone = []
            assert not gone, table


async def invite(case):
    path = f"/orgs/{case.work.org}/invites"
    await case.ask("POST", path, {"email": "new@example.test", "role": "editor"})
    await case.ask("GET", path)
    if case.person.home:
        return  # Alone in a personal space: there is no invitation to manage.
    for email, role, managed in (
        ("sent@example.test", "editor", case.allowed),
        ("admin@example.test", "admin", case.cell == "oui"),
    ):
        sent = await case.as_owner("POST", path, {"email": email, "role": role})
        for method, end, state in (("POST", "/resend", "pending"), ("DELETE", "", "canceled")):
            if case.allowed and not managed:
                refused = await case.request(
                    method, f"{path}/{sent['id']}{end}", headers=case.ways_in()[0]
                )
                assert (refused.status_code, error_code(refused)) == (403, "owner_required")
            else:
                await case.ask(method, f"{path}/{sent['id']}{end}")
            listed = {i["id"]: i["status"] for i in await case.as_owner("GET", path)}
            assert listed[sent["id"]] == (state if managed else "pending")
    if case.allowed:
        admin = await case.request(
            "POST", path, {"email": "other@example.test", "role": "admin"}, case.ways_in()[0]
        )
        assert admin.status_code == (201 if case.cell == "oui" else 403), admin.text
    assert len(listed) == 2 + case.allowed


async def review_see(case):
    clips = (await case.api.get(f"/public/review/{case.work.token}")).json()["clips"]
    assert [clip["id"] for clip in clips] == [str(case.work.clip)]
    assert (await case.api.get(clips[0]["preview_url"])).content == VIDEO


async def decide(case, **decision):
    response = await case.api.post(
        f"/public/review/{case.work.token}/clips/{case.work.clip}",
        json={"reviewer_name": "Client", **decision},
    )
    assert response.status_code == 201, response.text
    clip = await case.as_owner_clip()
    # The team reads the decision and applies it: the status stays theirs.
    assert clip["workflow_status"] == "new"
    return [(review["status"], review["comment"]) for review in clip["reviews"]]


async def review_comment(case):
    assert await decide(case, status="changes", comment="Shorter, please") == [
        ("changes", "Shorter, please")
    ]


async def review_approve(case):
    assert await decide(case, status="approved") == [("approved", "")]


async def review_download(case):
    clip = (await case.api.get(f"/public/review/{case.work.token}")).json()["clips"][0]
    assert (await case.api.get(clip["download_url"])).content == VIDEO
    closed = await case.as_owner(
        "POST", "/review-links", {"campaign_id": str(case.work.campaign), "allow_download": False}
    )
    clip = (await case.api.get(f"/public/review/{closed['token']}")).json()["clips"][0]
    assert clip["download_url"] is None
    refused = await case.api.get(clip["preview_url"], params={"download": "1"})
    assert refused.status_code == 403


def person(account, refusals, *, inside=True, home=False):
    name = f"{account or 'link'}{'-at-home' if home else ''}"
    return SimpleNamespace(name=name, account=account, refusals=refusals, inside=inside, home=home)


TOO_LOW = {(403, "role_required")}
UNKNOWN = {
    (404, "org_not_found"),
    (404, "clip_not_found"),
    (404, "job_not_found"),
    (404, "series_not_found"),
    (404, "export_not_found"),
    (404, "invite_not_found"),
    (404, "resource_not_found"),
    (422, "campaign_not_found"),
}
PEOPLE = {
    "Propriétaire (`owner`)": person("owner", set()),
    "Administrateur (`admin`)": person("admin", set()),
    "Membre (`editor`)": person("editor", TOO_LOW),
    "Lecteur (`viewer`)": person("viewer", TOO_LOW),
    "Relecteur externe, par lien": person(None, {(401, "missing_authorization")}),
    "Membre retiré": person("removed", UNKNOWN, inside=False),
    "Compte solo, chez l'agence": person("foreign", UNKNOWN, inside=False),
    "Compte solo, chez lui": person("foreign", {(409, "personal_org")}, home=True),
}
ACTIONS = {
    "Voir": see,
    "Commenter": comment,
    "Valider": approve,
    "Télécharger": download,
    "Lancer une vidéo": launch,
    "Supprimer": remove,
    "Inviter": invite,
}
BY_LINK = {see: review_see, comment: review_comment, approve: review_approve}
BY_LINK[download] = review_download


def cells():
    table = (ROOT / "docs" / "agency-rights.md").read_text().split("## Qui peut faire quoi")[1]
    lines = [line for line in table.split("\n## ")[0].splitlines() if line.startswith("|")]
    header, _, *rows = [[cell.strip() for cell in line.strip("|").split("|")] for line in lines]
    found = {
        (row[0], action): cell
        for row in rows
        for action, cell in zip(header[1:], row[1:], strict=True)
    }
    assert set(found) == set(product(PEOPLE, ACTIONS)), "The table and the tests differ"
    assert all(cell.startswith(("oui", "non")) for cell in found.values())
    return [
        pytest.param(who, action, cell, id=f"{PEOPLE[who].name}-{ACTIONS[action].__name__}")
        for (who, action), cell in found.items()
    ]


@pytest_asyncio.fixture
async def removed_member(pool, accounts):
    """In the agency for now: they launch a video before being removed."""
    accounts["removed"] = uuid4()
    async with pool.acquire() as conn:
        await conn.execute(
            "insert into auth.users(id,email) values($1,'removed@example.test')",
            accounts["removed"],
        )
        await conn.execute(
            "insert into organization_members(org_id,user_id,role) values($1,$2,'editor')",
            accounts["org_id"],
            accounts["removed"],
        )


@pytest.mark.parametrize(("who", "action", "cell"), cells())
async def test_cell(api, pool, accounts, removed_member, tmp_path, monkeypatch, who, action, cell):
    someone = PEOPLE[who]
    author = {"removed": "removed", "editor": "admin"}.get(someone.account, "editor")
    if someone.home:
        author = someone.account
    async with pool.acquire() as conn:
        work = await produce(
            conn,
            tmp_path,
            org_id=None if someone.home else accounts["org_id"],
            creator=accounts[author if someone.home else "owner"],
            author=accounts[author],
            video=VIDEO,
        )
        # Everyone could pay: only their rights may stop them.
        if someone.account:
            await subscribe(conn, accounts[someone.account])
    monkeypatch.setattr(jobs_svc.queue_svc, "enqueue_job", AsyncMock())
    case = Case(api, pool, accounts, work, someone, cell)
    link = await case.as_owner(
        "POST", "/review-links", {"campaign_id": str(work.campaign), "allow_download": True}
    )
    work.link, work.token = link["id"], link["token"]
    if someone.account == "removed":
        await case.as_owner("DELETE", f"/orgs/{work.org}/members/{accounts['removed']}")

    check = ACTIONS[action]
    if someone.account is None and case.allowed:
        check = BY_LINK[check]
    await check(case)
