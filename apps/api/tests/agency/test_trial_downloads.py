"""Agency features must not hand out the files GET /clips/{id}/download refuses to trials."""

import pytest
import pytest_asyncio

from app.agency import exports

from .helpers import headers
from .test_reviews import link, store_videos

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def set_trial(pool, accounts):
    """Put the clips' owner on the free trial, or end it.

    The billing branch ships trial_entitlements. Until it is merged, this stands in for it.
    """
    async with pool.acquire() as conn:
        if not await conn.fetchval("select to_regclass('public.trial_entitlements')"):
            await conn.execute("alter table profiles add column trial_granted_at timestamptz")
            await conn.execute(
                "create view trial_entitlements as "
                "select user_id from profiles where trial_granted_at is not null"
            )

    async def change(active: bool):
        async with pool.acquire() as conn:
            await conn.execute(
                "update profiles set trial_granted_at=case when $2 then now() end where user_id=$1",
                accounts["owner"],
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
