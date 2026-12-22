"""Agency features must not hand out the files GET /clips/{id}/download refuses to trials."""

import pytest
import pytest_asyncio

from app.agency import exports

from .helpers import headers, produce
from .test_reviews import link, store_videos

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def set_trial(pool, accounts):
    """Put an account on the free trial, or end it: by default the maker of the clips.

    The billing branch ships trial_entitlements. Until it is merged, this stands in for it.
    """
    async with pool.acquire() as conn:
        if not await conn.fetchval("select to_regclass('public.trial_entitlements')"):
            await conn.execute("alter table profiles add column trial_granted_at timestamptz")
            await conn.execute(
                "create view trial_entitlements as "
                "select user_id from profiles where trial_granted_at is not null"
            )

    async def change(active: bool, role: str = "owner"):
        async with pool.acquire() as conn:
            await conn.execute(
                "update profiles set trial_granted_at=case when $2 then now() end where user_id=$1",
                accounts[role],
                active,
            )

    await change(True)
    return change


async def test_a_trial_clip_is_never_exported(api, accounts, library_data, pool, set_trial):
    body = {"clip_ids": [str(clip) for clip in library_data["clips"]]}
    refused = await api.post("/library/exports", headers=headers(accounts), json=body)
    assert refused.status_code == 402, refused.text
    assert refused.json()["detail"]["code"] == "upgrade_required"
    assert not await exports.process_next_export(pool)

    # A colleague's paid plan does not unlock clips made on someone else's trial.
    colleague = await api.post("/library/exports", headers=headers(accounts, "editor"), json=body)
    assert colleague.status_code == 402

    await set_trial(False)
    accepted = await api.post("/library/exports", headers=headers(accounts), json=body)
    assert accepted.status_code == 202, accepted.text


async def test_a_trial_clip_can_be_reviewed_but_not_saved(
    api, accounts, library_data, pool, tmp_path, set_trial
):
    await store_videos(pool, library_data, tmp_path)
    created = await link(api, accounts, library_data, allow_download=True)
    path = "/public/review/" + created["token"]
    clip = (await api.get(path)).json()["clips"][0]
    assert clip["download_url"] is None
    assert (await api.get(clip["preview_url"])).status_code == 200
    saved = await api.get(clip["preview_url"], params={"download": "1"})
    assert saved.status_code == 403
    assert "plan" not in saved.text and "trial" not in saved.text

    await set_trial(False)
    clip = (await api.get(path)).json()["clips"][0]
    assert (await api.get(clip["download_url"])).status_code == 200


async def subscribe(pool, user_id, status):
    async with pool.acquire() as conn:
        await conn.execute("delete from subscriptions where user_id=$1", user_id)
        await conn.execute(
            "insert into subscriptions(user_id,plan_code,status) values($1,'starter',$2)",
            user_id,
            status,
        )


async def test_the_plan_of_the_agency_opens_what_its_members_made_on_a_trial(
    api, accounts, library_data, pool, tmp_path, set_trial
):
    await store_videos(pool, library_data, tmp_path)
    await set_trial(False)
    await set_trial(True, "editor")
    async with pool.acquire() as conn:
        for table, key in (("jobs", "id"), ("clips", "job_id")):
            await conn.execute(
                f"update {table} set user_id=$1 where {key}=$2",
                accounts["editor"],
                library_data["job"],
            )
    review = (
        "/public/review/" + (await link(api, accounts, library_data, allow_download=True))["token"]
    )
    clip = str(library_data["clips"][0])

    async def ways_out():
        """By a colleague of the maker, then by the client of the agency."""
        colleague = headers(accounts, "admin")
        shown = {c["id"]: c for c in (await api.get(review)).json()["clips"]}[clip]
        return [
            (await api.get(f"/clips/{clip}/download", headers=colleague)).status_code,
            (await api.get(f"/library/clips/{clip}", headers=colleague)).json()["downloadable"],
            (
                await api.post("/library/exports", headers=colleague, json={"clip_ids": [clip]})
            ).status_code,
            shown["download_url"] is not None,
        ]

    locked, opened = [402, False, 402, False], [200, True, 202, True]
    assert await ways_out() == locked
    # The plan of the agency is the plan of its owners, not of anyone in it.
    await subscribe(pool, accounts["admin"], "active")
    assert await ways_out() == locked
    await subscribe(pool, accounts["owner"], "canceled")
    assert await ways_out() == locked
    await subscribe(pool, accounts["owner"], "active")
    assert await ways_out() == opened


async def test_the_plan_of_the_agency_does_not_open_personal_clips(
    api, accounts, pool, tmp_path, set_trial
):
    await set_trial(False)
    await set_trial(True, "editor")
    await subscribe(pool, accounts["owner"], "active")
    async with pool.acquire() as conn:
        own = await produce(conn, tmp_path, creator=accounts["editor"], author=accounts["editor"])
    session = {"X-Test-Role": "editor"}
    refused = await api.get(f"/clips/{own.clip}/download", headers=session)
    assert refused.status_code == 402, refused.text
    assert refused.json()["detail"]["code"] == "upgrade_required"
    detail = (await api.get(f"/library/clips/{own.clip}", headers=session)).json()
    assert detail["downloadable"] is False
    assert (await api.get(detail["preview_url"])).status_code == 200
