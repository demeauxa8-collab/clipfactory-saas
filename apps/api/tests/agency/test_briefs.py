import asyncio

import pytest

from .helpers import headers

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize("role", ["viewer", "editor", "admin", "owner", "foreign"])
async def test_brief_roles_and_clip_compliance(api, accounts, library_data, role):
    h = headers(accounts, role)
    url = f"/campaigns/{library_data['campaign']}/brief"
    r = await api.get(url, headers=h)
    assert r.status_code == (404 if role == "foreign" else 200)
    if role != "foreign":
        assert r.json()["version"] == 0
    r = await api.put(
        url,
        headers=h,
        json={
            "rules": {"max_duration_seconds": 60, "required_hashtags": ["#sample"]},
            "expected_version": 0,
        },
    )
    assert r.status_code == (404 if role == "foreign" else 403 if role == "viewer" else 200), r.text
    clip = await api.get(f"/clips/{library_data['clips'][0]}/compliance", headers=h)
    assert clip.status_code == (404 if role == "foreign" else 200)
    if r.status_code == 200:
        body = clip.json()
        assert (body["brief_version"], body["status"]) == (1, "to_complete")
        assert body["rules"]["max_duration_seconds"]["status"] == "compliant"
        assert body["rules"]["required_hashtags"] == {
            "status": "to_complete",
            "reason": "Add to the publication text: #sample.",
            "action": "add_to_publication_text",
            "items": ["#sample"],
        }
        assert body["publication_text"] == "Clip 0\n#sample"
    elif role == "viewer":
        assert clip.json() == {
            "clip_id": str(library_data["clips"][0]),
            "brief_version": 0,
            "status": None,
            "rules": {},
            "publication_text": "Clip 0",
        }


async def test_versions_preserved_and_concurrent_compare_swap(api, accounts, library_data, pool):
    h = headers(accounts)
    url = f"/campaigns/{library_data['campaign']}/brief"
    body = {"rules": {"clip_count": 3}, "expected_version": 0}
    responses = await asyncio.gather(
        api.put(url, headers=h, json=body), api.put(url, headers=h, json=body)
    )
    assert sorted(r.status_code for r in responses) == [200, 409]
    r = await api.put(url, headers=h, json={"rules": {"clip_count": 2}, "expected_version": 1})
    assert r.status_code == 200 and r.json()["version"] == 2
    async with pool.acquire() as conn:
        assert await conn.fetchval("select count(*) from campaign_briefs") == 2
    assert (await api.get(url, headers=h)).json()["version"] == 2
    assert (await api.put(url, headers=h, json={"rules": {"clip_count": "3"}})).status_code == 422
