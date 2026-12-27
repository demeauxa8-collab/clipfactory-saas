"""A clip comes in two versions: its owner sees both, and keeps the one they prefer."""

import json
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from app.routers import clips, jobs
from app.services import storage
from fastapi import HTTPException

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def wiring(db_pool, monkeypatch, tmp_path):
    for module in (clips, jobs):
        monkeypatch.setattr(module, "get_pool", lambda: db_pool)
        monkeypatch.setattr(
            module.analytics, "fire_and_forget", lambda coroutine: coroutine.close()
        )
    monkeypatch.setattr(storage, "get_settings", lambda: SimpleNamespace(
        storage_backend="local", media_signing_secret="x" * 32,
        api_base_url="http://testserver", media_base_url="", storage_local_dir=str(tmp_path),
    ))


def version(n: int, text: str, start: float, end: float, *, marked: bool = True) -> dict:
    """What the worker writes (clip_store.ClipVersion)."""
    return {
        "hook_text": text, "rationale": f"why {n}", "transcript_excerpt": f"said {n}",
        "start_seconds": start, "end_seconds": end, "rendered_duration_seconds": end - start,
        "segments": [{"role": "single", "start": start, "end": end, "transcript_excerpt": "x"}],
        "r2_key": f"clips/0-{n}.mp4", "bytes": 1000 + n, "opens_on": f"opening {n}",
        "preview_r2_key": f"clips/0-{n}.preview.mp4" if marked else None, "other_texts": ["autre"],
    }


BOTH = (version(1, "Il a tout vendu", 10, 40), version(2, "Personne ne l'a cru", 25, 47.5))


async def saved_clip(pool, account, versions=BOTH) -> tuple[str, str]:
    """(video, clip), the row of the clip as the worker leaves it."""
    first = versions[0] if versions else version(1, "Ancien", 1, 20)
    async with pool.acquire() as conn:
        job_id = await conn.fetchval(
            """insert into jobs (user_id, campaign_id, source_url, target_clip_count,
                                 credits_estimated, status)
               values ($1, $2, 'https://youtu.be/abcdefghijk', 3, 1, 'completed') returning id""",
            *account,
        )
        clip_id = await conn.fetchval(
            """insert into clips (job_id, user_id, idx, title, hook_text, start_seconds,
                                  end_seconds, rendered_duration_seconds, segments, bytes,
                                  r2_key, preview_r2_key, versions)
               values ($1, $2, 0, 'Le départ', $3, $4, $5, $6, $7, $8, $9, $10, $11)
               returning id""",
            job_id, account[0], first["hook_text"], first["start_seconds"], first["end_seconds"],
            first["rendered_duration_seconds"], json.dumps(first["segments"]), first["bytes"],
            first["r2_key"], first["preview_r2_key"], json.dumps(versions),
        )
    return str(job_id), str(clip_id)


async def on_trial(pool, account) -> None:
    async with pool.acquire() as conn:
        await conn.execute("delete from credit_ledger where user_id = $1", account[0])
        await conn.execute("delete from subscriptions where user_id = $1", account[0])
        await conn.execute(
            "update profiles set trial_granted_at = now() where user_id = $1", account[0]
        )


def me(account) -> SimpleNamespace:
    return SimpleNamespace(user_id=str(account[0]))


def choice(number: int) -> SimpleNamespace:
    return SimpleNamespace(version=number)


async def choose_version(*asked):
    return await clips.choose_version.__wrapped__(None, *asked)  # without its rate limit


async def test_the_owner_sees_both_versions_and_never_where_their_files_are(db_pool, account):
    job_id, _ = await saved_clip(db_pool, account)
    [clip] = (await jobs.get_job(job_id, me(account))).clips
    assert clip.chosen_version is None and clip.hook_text == "Il a tout vendu"
    assert [(v.number, v.hook_text, v.opens_on) for v in clip.versions] == [
        (1, "Il a tout vendu", "opening 1"), (2, "Personne ne l'a cru", "opening 2"),
    ]
    assert clip.versions[1].rendered_duration_seconds == 22.5
    assert clip.versions[1].segments[0].start == 25
    assert "mp4" not in clip.model_dump_json()


async def test_each_version_is_watched_and_downloaded_before_any_choice(db_pool, account):
    _, clip_id = await saved_clip(db_pool, account)
    for number, file in ((None, "0-1"), (1, "0-1"), (2, "0-2")):
        watched = await clips.preview_clip(clip_id, me(account), number)
        assert f"/media/clips/{file}.mp4?" in watched.url
        assert f"/media/clips/{file}.jpg?" in watched.poster_url
    download = await clips.download_clip(clip_id, me(account), 2)
    assert "/media/clips/0-2.mp4?" in download.url and "-01-v2-le-depart.mp4" in download.url
    download = await clips.download_clip(clip_id, me(account))
    assert "-01-le-depart.mp4" in download.url


async def test_a_list_shows_both_versions_the_one_in_use_first(db_pool, account, tmp_path):
    _, clip_id = await saved_clip(db_pool, account)

    async def stills():
        [clip] = (await clips.clip_posters([UUID(clip_id)], me(account))).posters
        return clip.poster_url, clip.other_url

    assert await stills() == (None, None)
    (tmp_path / "clips").mkdir()
    for number in (1, 2):
        (tmp_path / "clips" / f"0-{number}.jpg").write_bytes(b"jpeg")
    shown, other = await stills()
    assert "/media/clips/0-1.jpg?" in shown and "/media/clips/0-2.jpg?" in other
    await choose_version(clip_id, choice(2), me(account))
    shown, other = await stills()
    assert "/media/clips/0-2.jpg?" in shown and "/media/clips/0-1.jpg?" in other


async def test_the_chosen_version_becomes_the_clip_until_another_is_chosen(db_pool, account):
    job_id, clip_id = await saved_clip(db_pool, account)
    kept = await choose_version(clip_id, choice(2), me(account))
    assert (kept.chosen_version, kept.hook_text) == (2, "Personne ne l'a cru")
    assert (kept.start_seconds, kept.end_seconds, kept.duration_seconds) == (25, 47.5, 22.5)
    assert kept.title == "Le départ" and len(kept.versions) == 2
    assert (await jobs.get_job(job_id, me(account))).clips == [kept]
    assert "/media/clips/0-2.mp4?" in (await clips.preview_clip(clip_id, me(account))).url

    back = await choose_version(clip_id, choice(1), me(account))
    assert (back.chosen_version, back.hook_text) == (1, "Il a tout vendu")
    assert "/media/clips/0-1.mp4?" in (await clips.download_clip(clip_id, me(account))).url


async def test_the_trial_only_ever_plays_marked_copies(db_pool, account):
    await on_trial(db_pool, account)
    _, clip_id = await saved_clip(db_pool, account)
    assert "/0-2.preview.mp4?" in (await clips.preview_clip(clip_id, me(account), 2)).url
    await choose_version(clip_id, choice(2), me(account))
    assert "/0-2.preview.mp4?" in (await clips.preview_clip(clip_id, me(account))).url

    _, unmarked = await saved_clip(
        db_pool, account, (BOTH[0], version(2, "Sans copie marquée", 25, 47.5, marked=False))
    )
    for ask in (clips.preview_clip(unmarked, me(account), 2),
                clips.download_clip(clip_id, me(account), 2)):
        with pytest.raises(HTTPException) as refused:
            await ask
        assert refused.value.status_code == 402


async def test_keeping_a_version_is_the_verdict_on_the_clip(db_pool, account):
    """One decision for the owner: a clip they turned down, then kept after all, is a good one."""
    _, clip_id = await saved_clip(db_pool, account)
    async with db_pool.acquire() as conn:
        await conn.execute(
            """insert into campaign_feedback (clip_id, user_id, campaign_id, kind, note)
               values ($1, $2, $3, 'bad', 'Trop lent')""",
            clip_id, *account,
        )
    await choose_version(clip_id, choice(2), me(account))
    async with db_pool.acquire() as conn:
        said = await conn.fetch(
            "select kind, note, campaign_id from campaign_feedback where clip_id = $1", clip_id
        )
    assert [tuple(row) for row in said] == [("good", None, account[1])]


@pytest.mark.parametrize("versions", [BOTH, ()], ids=["two versions", "an older clip"])
async def test_a_version_that_does_not_exist_is_not_found(db_pool, account, versions):
    job_id, clip_id = await saved_clip(db_pool, account, versions)
    missing = len(versions) + 1
    before = (await jobs.get_job(job_id, me(account))).clips
    for ask in (clips.preview_clip(clip_id, me(account), missing),
                clips.download_clip(clip_id, me(account), missing),
                choose_version(clip_id, choice(missing), me(account))):
        with pytest.raises(HTTPException) as refused:
            await ask
        assert refused.value.status_code == 404
    assert (await jobs.get_job(job_id, me(account))).clips == before


async def test_nobody_else_can_watch_or_choose(db_pool, account):
    job_id, clip_id = await saved_clip(db_pool, account)
    stranger = SimpleNamespace(user_id=str(uuid4()))
    for ask in (clips.preview_clip(clip_id, stranger, 2), clips.download_clip(clip_id, stranger, 2),
                choose_version(clip_id, choice(2), stranger)):
        with pytest.raises(HTTPException) as refused:
            await ask
        assert refused.value.status_code == 404
    assert (await jobs.get_job(job_id, me(account))).clips[0].chosen_version is None
