"""Who may preview and who may download a delivered clip, on the migrated schema."""

from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from app.routers import clips
from app.services import storage
from fastapi import HTTPException

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def wiring(db_pool, monkeypatch, tmp_path):
    monkeypatch.setattr(clips, "get_pool", lambda: db_pool)
    monkeypatch.setattr(clips.analytics, "fire_and_forget", lambda coroutine: coroutine.close())
    monkeypatch.setattr(storage, "get_settings", lambda: SimpleNamespace(
        storage_backend="local", media_signing_secret="x" * 32,
        api_base_url="http://testserver", media_base_url="", storage_local_dir=str(tmp_path),
    ))


async def delivered_clip(pool, user_id, preview_key: str | None = None) -> str:
    async with pool.acquire() as conn:
        campaign_id = await conn.fetchval(
            "insert into campaigns (user_id, name) values ($1, 'Podcast') returning id", user_id
        )
        job_id = await conn.fetchval(
            """insert into jobs (user_id, campaign_id, source_url, target_clip_count,
                                 credits_estimated, status)
               values ($1, $2, 'https://youtu.be/abcdefghijk', 3, 1, 'completed')
               returning id""",
            user_id,
            campaign_id,
        )
        return str(await conn.fetchval(
            """insert into clips (job_id, user_id, idx, title, start_seconds, end_seconds,
                                  r2_key, preview_r2_key)
               values ($1, $2, 0, 'Premier clip', 1, 20, 'clips/0.mp4', $3) returning id""",
            job_id,
            user_id,
            preview_key,
        ))


@pytest_asyncio.fixture
async def trial_user(db_pool):
    user_id = uuid4()
    async with db_pool.acquire() as conn:
        await conn.execute(
            """insert into auth.users (id, email, email_confirmed_at)
               values ($1, 'viewer@tests.clipsfactory.app', now())""",
            user_id,
        )
    return user_id


async def test_trial_previews_freely_and_pays_to_download(db_pool, trial_user):
    clip_id = await delivered_clip(db_pool, trial_user, "clips/0.preview.mp4")
    user = SimpleNamespace(user_id=str(trial_user))

    preview = await clips.preview_clip(clip_id, user)
    assert "/media/clips/0.preview.mp4?" in preview.url and "dl=" not in preview.url
    with pytest.raises(HTTPException) as refused:
        await clips.download_clip(clip_id, user)
    assert refused.value.status_code == 402
    assert refused.value.detail["code"] == "upgrade_required"

    # Stripe says "active" while a delayed payment is on its way: nothing opens yet.
    async with db_pool.acquire() as conn:
        subscription_id = await conn.fetchval(
            """insert into subscriptions (user_id, plan_code, status, stripe_subscription_id)
               values ($1, 'starter', 'active', 'sub_unlock') returning id""",
            trial_user,
        )
    with pytest.raises(HTTPException) as refused:
        await clips.download_clip(clip_id, user)
    assert refused.value.status_code == 402
    assert "/media/clips/0.preview.mp4?" in (await clips.preview_clip(clip_id, user)).url

    # Paying unlocks the files that are already rendered, nothing is re-run.
    async with db_pool.acquire() as conn:
        await conn.execute(
            """insert into credit_ledger (user_id, delta, reason, subscription_id)
               values ($1, 12, 'subscription_grant', $2)""",
            trial_user, subscription_id,
        )
    download = await clips.download_clip(clip_id, user)
    assert "dl=clipsfactory-podcast-01-premier-clip.mp4" in download.url
    assert "/media/clips/0.mp4?" in (await clips.preview_clip(clip_id, user)).url


async def test_paid_account_download_is_unchanged(db_pool, account):
    clip_id = await delivered_clip(db_pool, account[0])
    download = await clips.download_clip(clip_id, SimpleNamespace(user_id=str(account[0])))
    assert "/media/clips/0.mp4?" in download.url


async def test_other_accounts_get_neither(db_pool, trial_user, account):
    clip_id = await delivered_clip(db_pool, trial_user)
    stranger = SimpleNamespace(user_id=str(account[0]))
    for endpoint in (clips.preview_clip, clips.download_clip):
        with pytest.raises(HTTPException) as refused:
            await endpoint(clip_id, stranger)
        assert refused.value.status_code == 404


async def test_posters_are_signed_for_their_owner_and_null_when_missing(
    db_pool, trial_user, account, tmp_path
):
    clip_id = await delivered_clip(db_pool, trial_user)
    foreign = await delivered_clip(db_pool, account[0])
    user = SimpleNamespace(user_id=str(trial_user))

    async def posters():
        answer = await clips.clip_posters([UUID(clip_id), UUID(foreign), uuid4()], user)
        return [(str(p.clip_id), p.poster_url) for p in answer.posters]

    assert await posters() == [(clip_id, None)]
    (tmp_path / "clips").mkdir()
    (tmp_path / "clips" / "0.jpg").write_bytes(b"jpeg")
    [(owned, url)] = await posters()
    assert owned == clip_id and "/media/clips/0.jpg?exp=" in url
