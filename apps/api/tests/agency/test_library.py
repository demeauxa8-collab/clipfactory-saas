from uuid import uuid4

import pytest

from app.agency.workflow import can_transition

from .helpers import headers

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize(
    ("old", "new", "allowed"),
    [
        ("new", "approved", True),
        ("new", "published", False),
        ("approved", "published", True),
        ("delivered", "published", True),
        ("shortlisted", "published", False),
        ("rejected", "published", False),
        ("changes_requested", "published", False),
        ("published", "approved", False),
        ("approved", "approved", True),
        ("unknown", "approved", False),
        ("approved", "unknown", False),
        ("rejected", "new", True),
    ],
)
async def test_transition_contract(old, new, allowed):
    assert can_transition(old, new) == allowed


@pytest.mark.parametrize("sort", ["created_desc", "created_asc", "score_desc", "score_asc"])
async def test_stable_cursor_and_filters(api, accounts, library_data, sort):
    h = headers(accounts)
    seen = []
    params = {"sort": sort, "limit": 1}
    for _ in range(3):
        r = await api.get("/library/clips", headers=h, params=params)
        assert r.status_code == 200, r.text
        data = r.json()
        seen.extend(x["id"] for x in data["items"])
        if data["next_cursor"]:
            params["cursor"] = data["next_cursor"]
    assert len(set(seen)) == 3
    assert set(seen) == {str(x) for x in library_data["clips"]}
    params = {
        "client_id": str(library_data["client"]),
        "campaign_id": str(library_data["campaign"]),
        "score_min": 80,
        "score_max": 99,
        "duration_min": 29,
        "duration_max": 31,
        "text": "Clip",
        "created_from": "2020-01-01T00:00:00Z",
    }
    assert len((await api.get("/library/clips", headers=h, params=params)).json()["items"]) == 2
    assert not (await api.get("/library/clips", headers=h, params={"text": "%"})).json()["items"]
    assert (
        await api.get("/library/clips", headers=h, params={"cursor": "invalid"})
    ).status_code == 422
    assert (
        await api.get("/library/clips", headers=h, params={"score_min": 90, "score_max": 10})
    ).status_code == 422
    assert (await api.get("/library/clips", headers=h, params={"limit": 51})).status_code == 422
    assert (
        await api.get("/library/clips", headers=h, params={"client_id": str(uuid4())})
    ).status_code == 404


@pytest.mark.parametrize("role", ["owner", "admin", "editor", "viewer", "foreign"])
async def test_bulk_rights_and_history(api, accounts, library_data, role):
    h = headers(accounts, role)
    cid = str(library_data["clips"][0])
    r = await api.post(
        "/library/clips/bulk",
        headers=h,
        json={
            "clip_ids": [cid],
            "workflow_status": "approved",
            "add_tags": ["ready"],
            "assignee_user_id": str(accounts["editor"]),
            "internal_note": "Check",
            "reason": "Reviewed",
        },
    )
    assert r.status_code == (404 if role == "foreign" else 403 if role == "viewer" else 200), r.text
    history = await api.get(f"/library/clips/{cid}/history", headers=h)
    assert history.status_code == (404 if role == "foreign" else 200)
    if r.status_code == 200:
        assert len(history.json()) == 2 and history.json()[-1]["reason"] == "Reviewed"
        data = (
            await api.get(
                "/library/clips",
                headers=h,
                params={
                    "status": "approved",
                    "tags": "ready",
                    "assignee_user_id": str(accounts["editor"]),
                },
            )
        ).json()
        assert len(data["items"]) == 1 and data["items"][0]["internal_note"] == "Check"


async def test_bulk_all_or_nothing(api, accounts, library_data, pool):
    h = headers(accounts)
    c1, c2 = library_data["clips"][:2]
    async with pool.acquire() as conn:
        await conn.execute("update clips set workflow_status='published' where id=$1", c2)
    r = await api.post(
        "/library/clips/bulk",
        headers=h,
        json={"clip_ids": [str(c1), str(c2)], "workflow_status": "approved"},
    )
    assert r.status_code == 409
    async with pool.acquire() as conn:
        assert await conn.fetchval("select workflow_status from clips where id=$1", c1) == "new"
        assert (
            await conn.fetchval("select count(*) from clip_status_events where clip_id=$1", c1) == 1
        )
    r = await api.post(
        "/library/clips/bulk",
        headers=h,
        json={"clip_ids": [str(c1), str(library_data["foreign_clip"])], "add_tags": ["x"]},
    )
    assert r.status_code == 404
    r = await api.post(
        "/library/clips/bulk",
        headers=h,
        json={"clip_ids": [str(c1)], "assignee_user_id": str(accounts["foreign"])},
    )
    assert r.status_code == 404
    assert (
        await api.get(f"/library/clips/{library_data['foreign_clip']}/history", headers=h)
    ).status_code == 404
    for payload in (
        {"clip_ids": []},
        {"clip_ids": [str(c1)]},
        {"clip_ids": [str(c1)] * 201, "add_tags": ["x"]},
        {"clip_ids": [str(c1)], "internal_note": "x" * 5001},
    ):
        assert (await api.post("/library/clips/bulk", headers=h, json=payload)).status_code == 422


async def test_assignment_clear_and_tag_remove(api, accounts, library_data):
    h = headers(accounts)
    base = {"clip_ids": [str(library_data["clips"][0])]}
    assert (
        await api.post(
            "/library/clips/bulk",
            headers=h,
            json={**base, "add_tags": ["a", "b"], "assignee_user_id": str(accounts["editor"])},
        )
    ).status_code == 200
    assert (
        await api.post(
            "/library/clips/bulk",
            headers=h,
            json={**base, "remove_tags": ["a"], "assignee_user_id": None},
        )
    ).status_code == 200
    items = (await api.get("/library/clips", headers=h, params={"tags": "b"})).json()["items"]
    assert items[0]["tags"] == ["b"] and items[0]["assignee_user_id"] is None
