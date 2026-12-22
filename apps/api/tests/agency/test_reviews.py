from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.agency import reviews
from app.agency.settings import AgencySettings

from .helpers import headers

pytestmark = pytest.mark.asyncio


async def link(api, accounts, data, **extra):
    response = await api.post(
        "/review-links",
        headers=headers(accounts),
        json={"campaign_id": str(data["campaign"]), **extra},
    )
    assert response.status_code == 201, response.text
    return response.json()


@pytest.mark.parametrize("role", ["viewer", "editor", "admin", "owner", "foreign"])
async def test_review_roles(api, accounts, library_data, role):
    r = await api.post(
        "/review-links",
        headers=headers(accounts, role),
        json={"campaign_id": str(library_data["campaign"])},
    )
    assert r.status_code == (404 if role == "foreign" else 403 if role == "viewer" else 201), r.text
    r = await api.get(
        "/review-links",
        headers=headers(accounts, role),
        params={"campaign_id": str(library_data["campaign"])},
    )
    assert r.status_code == (404 if role == "foreign" else 200)


async def test_public_review_decision_privacy_and_owner_visibility(
    api, accounts, library_data, pool, monkeypatch
):
    from app import main

    created = await link(api, accounts, library_data)
    token = created["token"]
    captured = []
    monkeypatch.setattr(
        main, "_record_api_request", lambda request, _: captured.append(request.url.path)
    )
    r = await api.get("/public/review/" + token)
    assert r.status_code == 200, r.text
    data = r.json()
    assert len(data["clips"]) == 3 and data["campaign_name"] == "Launch"
    assert all(c["download_url"] is None for c in data["clips"])
    assert "r2_key" not in r.text and "internal_note" not in r.text
    assert token not in captured[-1] and "{token}" in captured[-1]
    cid = str(library_data["clips"][0])
    r = await api.post(
        f"/public/review/{token}/clips/{cid}",
        json={"reviewer_name": "Reviewer", "status": "changes", "comment": "Shorten the opening"},
    )
    assert r.status_code == 201
    listed = (
        await api.get(
            "/review-links",
            headers=headers(accounts),
            params={"campaign_id": str(library_data["campaign"])},
        )
    ).json()
    assert listed["decisions"][0]["status"] == "changes"
    assert token not in str(listed)
    async with pool.acquire() as conn:
        stored = await conn.fetchval("select token_hash from review_links")
        assert len(stored) == 64 and token not in stored
        for role in ("anon", "authenticated"):
            assert not await conn.fetchval(
                "select has_table_privilege($1,$2,$3)", role, "review_links", "SELECT"
            )
            assert not await conn.fetchval(
                "select has_table_privilege($1,$2,$3)", role, "clip_reviews", "SELECT"
            )


async def test_revoked_expired_false_tokens_and_scope(api, accounts, library_data, pool):
    created = await link(api, accounts, library_data)
    path = "/public/review/" + created["token"]
    assert (
        await api.delete("/review-links/" + created["id"], headers=headers(accounts, "viewer"))
    ).status_code == 403
    assert (
        await api.delete("/review-links/" + created["id"], headers=headers(accounts, "foreign"))
    ).status_code == 404
    assert (
        await api.delete("/review-links/" + created["id"], headers=headers(accounts))
    ).status_code == 204
    assert (await api.get(path)).status_code == 404
    assert (
        await api.post(
            path + "/clips/" + str(library_data["clips"][0]),
            json={"reviewer_name": "Reviewer", "status": "approved"},
        )
    ).status_code == 404
    created = await link(
        api,
        accounts,
        library_data,
        scope="job",
        job_id=str(library_data["job"]),
        allow_download=True,
    )
    path = "/public/review/" + created["token"]
    assert all(c["download_url"] for c in (await api.get(path)).json()["clips"])
    assert (
        await api.post(
            path + "/clips/" + str(library_data["foreign_clip"]),
            json={"reviewer_name": "Reviewer", "status": "approved"},
        )
    ).status_code == 404
    async with pool.acquire() as conn:
        await conn.execute("update review_links set expires_at=now()-interval '1 second'")
    for p in (path, "/public/review/false-token"):
        assert (await api.get(p)).status_code == 404
        assert (
            await api.post(
                p + "/clips/" + str(library_data["clips"][0]),
                json={"reviewer_name": "Reviewer", "status": "approved"},
            )
        ).status_code == 404
    assert (
        await api.post(
            "/review-links",
            headers=headers(accounts),
            json={"scope": "job", "job_id": str(uuid4())},
        )
    ).status_code == 404


async def test_review_validation_and_rate_limits(api, accounts, library_data, monkeypatch):
    created = await link(api, accounts, library_data)
    path = f"/public/review/{created['token']}/clips/{library_data['clips'][0]}"
    for data in (
        {"reviewer_name": " ", "status": "approved"},
        {"reviewer_name": "Reviewer", "status": "changes"},
        {"reviewer_name": "Reviewer", "status": "approved", "comment": "x" * 2001},
        {"reviewer_name": "Reviewer", "status": "other"},
    ):
        assert (await api.post(path, json=data)).status_code == 422
    monkeypatch.setattr(
        reviews,
        "get_agency_settings",
        lambda: AgencySettings(
            _env_file=None, public_write_limit="2/minute", public_read_limit="2/minute"
        ),
    )
    for _ in range(2):
        assert (
            await api.post(path, json={"reviewer_name": "Reviewer", "status": "approved"})
        ).status_code == 201
    assert (
        await api.post(path, json={"reviewer_name": "Reviewer", "status": "approved"})
    ).status_code == 429
    for _ in range(2):
        assert (await api.get("/public/review/" + created["token"])).status_code == 200
    assert (await api.get("/public/review/" + created["token"])).status_code == 429
    for body in (
        {
            "campaign_id": str(library_data["campaign"]),
            "expires_at": (datetime.now(UTC) - timedelta(seconds=1)).isoformat(),
        },
        {"scope": "job"},
    ):
        assert (
            await api.post("/review-links", headers=headers(accounts), json=body)
        ).status_code == 422


async def test_job_link_excludes_other_completed_sources_in_same_campaign(
    api, pool, accounts, library_data
):
    async with pool.acquire() as conn:
        job = await conn.fetchval(
            """insert into jobs(user_id,campaign_id,source_url,target_clip_count,
            credits_estimated,status) values($1,$2,'https://youtu.be/source00005',1,1,
            'completed') returning id""",
            accounts["owner"],
            library_data["campaign"],
        )
        clip = await conn.fetchval(
            """insert into clips(user_id,job_id,idx,start_seconds,end_seconds,r2_key)
            values($1,$2,0,0,20,'clips/second-source.mp4') returning id""",
            accounts["owner"],
            job,
        )
    campaign_link = await link(api, accounts, library_data)
    job_link = await link(api, accounts, library_data, scope="job", job_id=str(library_data["job"]))
    assert len((await api.get(f"/public/review/{campaign_link['token']}")).json()["clips"]) == 4
    assert len((await api.get(f"/public/review/{job_link['token']}")).json()["clips"]) == 3
    assert (
        await api.post(
            f"/public/review/{job_link['token']}/clips/{clip}",
            json={"reviewer_name": "Reviewer", "status": "approved"},
        )
    ).status_code == 404


async def test_one_link_cannot_use_up_the_budget_of_another(
    api, monkeypatch, accounts, library_data
):
    """Every visitor reaches the API through the site's servers, so with the same addresses."""
    from app import main

    captured = []
    monkeypatch.setattr(
        main, "_record_api_request", lambda request, _: captured.append(request.url.path)
    )
    monkeypatch.setattr(
        reviews,
        "get_agency_settings",
        lambda: AgencySettings(
            _env_file=None, public_read_limit="2/minute", public_write_limit="2/minute"
        ),
    )
    decision = {"reviewer_name": "Reviewer", "status": "approved"}
    busy, quiet = [(await link(api, accounts, library_data))["token"] for _ in range(2)]

    def decide(token, clip):
        return api.post(f"/public/review/{token}/clips/{clip}", json=decision)

    for n in range(3):
        assert (await api.get(f"/public/review/unknown-{n}")).status_code == 404
    for clip, expected in zip(library_data["clips"], (200, 200, 429), strict=True):
        assert (await api.get(f"/public/review/{busy}")).status_code == expected
        assert (await decide(busy, clip)).status_code == (429 if expected == 429 else 201)
    assert not any(busy in path for path in captured)
    assert (await api.get(f"/public/review/{quiet}")).status_code == 200
    assert (await decide(quiet, library_data["clips"][0])).status_code == 201


async def test_a_client_can_decide_on_a_full_page_in_one_go(api, accounts, library_data):
    token = (await link(api, accounts, library_data))["token"]
    path = f"/public/review/{token}/clips/{library_data['clips'][0]}"
    decision = {"reviewer_name": "Reviewer", "status": "approved"}
    page = 50
    assert [(await api.post(path, json=decision)).status_code for _ in range(page)] == [201] * page


async def store_videos(pool, library_data, root):
    async with pool.acquire() as conn:
        for row in await conn.fetch(
            "select r2_key from clips where id=any($1::uuid[])", library_data["clips"]
        ):
            path = root / row["r2_key"]
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"0123456789")


async def test_a_client_plays_clips_without_learning_internal_ids(
    api, accounts, library_data, pool, tmp_path
):
    await store_videos(pool, library_data, tmp_path)
    created = await link(api, accounts, library_data)
    response = await api.get("/public/review/" + created["token"])
    for internal in (accounts["owner"], accounts["org_id"], library_data["job"], "attempt"):
        assert str(internal) not in response.text
    clip = response.json()["clips"][0]

    video = await api.get(clip["preview_url"], headers={"Range": "bytes=2-4"})
    assert video.status_code == 206 and video.content == b"234"
    assert video.headers["content-type"] == "video/mp4"
    assert "attachment" not in video.headers.get("content-disposition", "")

    # The link does not allow downloads, so no variation of the preview URL gives one.
    assert clip["download_url"] is None
    saved = await api.get(clip["preview_url"], params={"download": "1"})
    assert saved.status_code == 403, saved.headers

    assert (
        await api.get(
            f"/public/review/{created['token']}/clips/{library_data['foreign_clip']}/video"
        )
    ).status_code == 404
    await api.delete("/review-links/" + created["id"], headers=headers(accounts))
    assert (await api.get(clip["preview_url"])).status_code == 404


async def test_a_link_that_allows_downloads_names_the_file(
    api, accounts, library_data, pool, tmp_path
):
    await store_videos(pool, library_data, tmp_path)
    created = await link(api, accounts, library_data, allow_download=True)
    data = (await api.get("/public/review/" + created["token"])).json()
    clip = next(c for c in data["clips"] if c["id"] == str(library_data["clips"][0]))
    saved = await api.get(clip["download_url"])
    assert saved.status_code == 200 and saved.content == b"0123456789"
    assert saved.headers["content-disposition"] == 'attachment; filename="Launch_Clip_0.mp4"'
    preview = await api.get(clip["preview_url"])
    assert "attachment" not in preview.headers.get("content-disposition", "")


async def test_a_missing_file_is_a_404_for_the_client(api, accounts, library_data):
    created = await link(api, accounts, library_data)
    data = (await api.get("/public/review/" + created["token"])).json()
    assert (await api.get(data["clips"][0]["preview_url"])).status_code == 404


async def test_a_clip_the_agency_rejected_is_not_shown_to_the_client(
    api, accounts, library_data, pool, tmp_path
):
    await store_videos(pool, library_data, tmp_path)
    rejected = str(library_data["clips"][0])
    created = await link(api, accounts, library_data)
    path = "/public/review/" + created["token"]
    updated = await api.post(
        "/library/clips/bulk",
        headers=headers(accounts),
        json={"clip_ids": [rejected], "workflow_status": "rejected"},
    )
    assert updated.status_code == 200, updated.text

    shown = [clip["id"] for clip in (await api.get(path)).json()["clips"]]
    assert sorted(shown) == sorted(str(clip) for clip in library_data["clips"][1:])
    assert (await api.get(f"{path}/clips/{rejected}/video")).status_code == 404
    decision = {"reviewer_name": "Reviewer", "status": "approved"}
    assert (await api.post(f"{path}/clips/{rejected}", json=decision)).status_code == 404

    await api.post(
        "/library/clips/bulk",
        headers=headers(accounts),
        json={"clip_ids": [rejected], "workflow_status": "shortlisted"},
    )
    assert len((await api.get(path)).json()["clips"]) == 3
