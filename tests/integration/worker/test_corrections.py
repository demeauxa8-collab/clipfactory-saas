"""A word put right in a delivered clip, on PostgreSQL. The film itself is mocked here: it is made
for real in apps/worker/tests/test_corrections.py."""

import asyncio
import json
import os
import time
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from app.pipeline import clip_store, corrections
from app.pipeline.clip_render import ClipRejected
from app.pipeline.corrections import correct_next, forget_old_rushes, keep_correcting

pytestmark = pytest.mark.asyncio

SAID = "Chez Velo on vend des vélos et Velo livre".split()
WORDS = [{"kind": "title", "at": 0, "text": text} for text in ("Velo", "livre")]
WORDS += [{"kind": "said", "at": 100 * n, "text": text} for n, text in enumerate(SAID)]
VELO = {"0": "Vélomiro", "3": "Vélomiro", "9": "Vélomiro"}  # everywhere it is written


@pytest.fixture
def desk(monkeypatch, tmp_path):
    """The storage is a folder, and a film is the list of words it was asked."""
    here = SimpleNamespace(files=tmp_path / "files", made=[], during=None)

    def download(key, path):
        Path(path).write_bytes((here.files / key).read_bytes())

    def upload(path, key, *_):
        target = here.files / key
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(Path(path).read_bytes())
        return target.stat().st_size

    async def render(*, timeline, source, out_path, source_sha256, extra_manifest):
        here.made.append(extra_manifest["correction"]["words"])
        if here.during:
            await here.during()
        assert Path(source).read_bytes() == b"rushes" and source_sha256 == "a" * 64
        Path(out_path).write_text(json.dumps(timeline))
        sidecar = Path(out_path).with_suffix(".manifest.json")
        sidecar.write_text("{}")
        return SimpleNamespace(output_path=out_path, manifest_path=str(sidecar))

    async def marked(film, copy):
        Path(copy).write_bytes(b"marked")

    async def poster(_film, key):
        upload(__file__, key.removesuffix(".mp4") + ".jpg")
        return 1

    settings = corrections.get_settings().model_copy(
        update={"worker_tmp_dir": str(tmp_path / "work")})
    monkeypatch.setattr(corrections, "get_settings", lambda: settings)
    monkeypatch.setattr(corrections, "render_timeline_candidate", render)
    monkeypatch.setattr(corrections, "render_trial_preview", marked)
    monkeypatch.setattr(corrections, "respelled", lambda line, edits: {**line, "edits": edits})
    monkeypatch.setattr(corrections, "download_file", download)
    monkeypatch.setattr(clip_store, "upload_file", upload)
    monkeypatch.setattr(clip_store, "upload_poster", poster)
    for module in (corrections, clip_store):
        monkeypatch.setattr(module, "delete_file", lambda key: (here.files / key).unlink(
            missing_ok=True))
    monkeypatch.setattr(corrections, "kept_since", lambda prefix, moment: [
        str(p.relative_to(here.files)) for p in (here.files / prefix).rglob("*")
        if p.is_file() and p.stat().st_mtime < moment])
    here.upload = upload
    here.stored = lambda: sorted(
        str(p.relative_to(here.files)) for p in here.files.rglob("*") if p.is_file())
    return here


async def delivered(pool, account, desk, *, versions=2, marked=False):
    """A clip and its rushes, as the worker leaves them."""
    user_id, campaign_id = account
    job_id = await pool.fetchval(
        """insert into jobs (user_id, campaign_id, source_url, target_clip_count,
                             credits_estimated, status)
           values ($1, $2, 'https://youtu.be/abcdefghijk', 1, 1, 'completed') returning id""",
        user_id, campaign_id)
    stem = f"clips/{user_id}/{job_id}/first/0"
    films = [{
        "hook_text": "Velo livre", "rationale": "Qui est Velo ?", "bytes": 10,
        "transcript_excerpt": " ".join(SAID), "start_seconds": 1.0, "end_seconds": 31.0,
        "segments": [{"role": "single", "start": 1.0, "end": 31.0, "at": 0,
                      "transcript_excerpt": " ".join(SAID)}],
        "rendered_duration_seconds": 30.0, "r2_key": f"{stem}-{n}.mp4",
        "preview_r2_key": f"{stem}-{n}.preview.mp4" if marked else None,
        "opens_on": "", "other_texts": ["Chez velo, on livre", "Ils livrent"],
    } for n in range(1, versions + 1)]
    first = films[0]
    clip_id = await pool.fetchval(
        """insert into clips (job_id, user_id, idx, title, hook_text, transcript_excerpt,
                              start_seconds, end_seconds, rendered_duration_seconds, segments,
                              r2_key, preview_r2_key, versions)
           values ($1, $2, 0, 'Velo livre tout', $3, $4, 1, 31, 30, $5, $6, $7, $8) returning id""",
        job_id, user_id, first["hook_text"], first["transcript_excerpt"],
        json.dumps(first["segments"]), first["r2_key"], first["preview_r2_key"],
        json.dumps(films))
    await asyncio.to_thread(desk.files.mkdir, exist_ok=True)
    for n in range(1, versions + 1):
        for key, content in (
            (f"rushes/{n}.mp4", b"rushes"), (f"{stem}-{n}.mp4", b"film"), (f"{stem}-{n}.jpg", b"s"),
            (f"{stem}-{n}.manifest.json", json.dumps({
                "source_sha256": "a" * 64, "output_sha256": "b" * 64,
                "rushes": {"timeline": {"n": n}}}).encode()),
        ):
            source = desk.files / "new"
            source.write_bytes(content)
            desk.upload(source, key)
            source.unlink()
        await pool.execute(
            """insert into clip_words (clip_id, version, user_id, job_id, words, rushes_key,
                                       manifest_key)
               values ($1, $2, $3, $4, $5, $6, $7)""",
            clip_id, n, user_id, job_id, json.dumps(WORDS), f"rushes/{n}.mp4",
            f"{stem}-{n}.manifest.json")
    return clip_id


async def ask(pool, clip_id, edits, version=1):
    await pool.execute(
        """update clip_words set asked = $3, asked_at = clock_timestamp()
            where clip_id = $1 and version = $2""", clip_id, version, json.dumps(edits))


async def state(pool, clip_id, version=1):
    clip = await pool.fetchrow("select * from clips where id = $1", clip_id)
    words = await pool.fetchrow(
        "select * from clip_words where clip_id = $1 and version = $2", clip_id, version)
    return clip, json.loads(clip["versions"]), words


async def test_nobody_waits(db_pool, account, desk):
    await delivered(db_pool, account, desk)
    assert await correct_next(db_pool) is False


async def test_the_corrected_film_takes_the_place_of_the_old_one(db_pool, account, desk):
    clip_id = await delivered(db_pool, account, desk)
    before, (old, other), _ = await state(db_pool, clip_id)
    await ask(db_pool, clip_id, VELO)

    async def still_there():
        assert await state(db_pool, clip_id) and (await state(db_pool, clip_id))[0] == before

    desk.during = still_there
    assert await correct_next(db_pool) is True
    clip, (new, untouched), words = await state(db_pool, clip_id)
    assert untouched == other
    assert new["r2_key"] != old["r2_key"] and (desk.files / new["r2_key"]).is_file()
    assert (desk.files / old["r2_key"]).is_file()  # somebody may be downloading it
    assert json.loads((desk.files / new["r2_key"]).read_text()) == {"n": 1, "edits": VELO}
    # the row of the clip describes the version in use
    assert (clip["r2_key"], clip["hook_text"]) == (new["r2_key"], "Vélomiro livre")
    assert (new["hook_text"], clip["title"]) == ("Vélomiro livre", "Vélomiro livre tout")
    assert new["rationale"] == "Qui est Vélomiro ?"
    assert new["other_texts"] == ["Chez Vélomiro, on livre", "Ils livrent"]
    assert new["segments"][0]["transcript_excerpt"] == new["transcript_excerpt"] == (
        "Chez Vélomiro on vend des vélos et Vélomiro livre")
    same = ("start_seconds", "end_seconds", "rendered_duration_seconds", "opens_on")
    assert [new[k] for k in same] == [old[k] for k in same]
    assert words["made"] == words["asked"] and words["renders"] == 1
    assert (words["claimed_at"], words["failed_at"], words["tries"]) == (None, None, 0)
    assert await correct_next(db_pool) is False
    assert not (Path(corrections.get_settings().worker_tmp_dir) / "corrections").exists()


async def test_a_word_put_right_in_one_place_leaves_the_other_texts_alone(db_pool, account, desk):
    clip_id = await delivered(db_pool, account, desk)
    await ask(db_pool, clip_id, {"4": "ont"})
    await correct_next(db_pool)
    clip, (new, _), _ = await state(db_pool, clip_id)
    assert clip["title"] == "Velo livre tout" and new["hook_text"] == "Velo livre"
    await ask(db_pool, clip_id, {"4": "ont", "3": "Vélomiro"})  # once out of three
    await correct_next(db_pool)
    clip, (new, _), _ = await state(db_pool, clip_id)
    assert clip["title"] == "Velo livre tout" and "Chez Velo ont" in new["transcript_excerpt"]


async def test_the_version_nobody_chose_is_put_right_beside_the_one_in_use(db_pool, account, desk):
    clip_id = await delivered(db_pool, account, desk)
    before, _, _ = await state(db_pool, clip_id)
    await ask(db_pool, clip_id, {"4": "ont"}, version=2)
    await correct_next(db_pool)
    clip, (first, second), _ = await state(db_pool, clip_id)
    assert clip["r2_key"] == before["r2_key"] == first["r2_key"]
    await db_pool.execute("update clips set chosen_version = 2 where id = $1", clip_id)
    await ask(db_pool, clip_id, {"4": "ont", "0": "Vélomiro"}, version=2)
    await correct_next(db_pool)
    clip, (_, again), _ = await state(db_pool, clip_id)
    assert clip["r2_key"] == again["r2_key"] != second["r2_key"]
    assert clip["hook_text"] == "Vélomiro livre"


async def test_a_clip_of_the_trial_gets_its_marked_copy_again(db_pool, account, desk):
    clip_id = await delivered(db_pool, account, desk, marked=True)
    await ask(db_pool, clip_id, VELO)
    await correct_next(db_pool)
    clip, (new, _), _ = await state(db_pool, clip_id)
    assert clip["preview_r2_key"] == new["preview_r2_key"] == new["r2_key"].replace(
        ".mp4", ".preview.mp4")
    assert (desk.files / new["preview_r2_key"]).read_bytes() == b"marked"


@pytest.mark.parametrize(("error", "tried"), [
    (ClipRejected("timeline_refused:words"), 1), (OSError("No space left on device"), 3)])
async def test_a_correction_that_cannot_be_made_changes_nothing(
    db_pool, account, desk, monkeypatch, error, tried
):
    clip_id = await delivered(db_pool, account, desk)
    before, _, _ = await state(db_pool, clip_id)
    files = desk.stored()
    await ask(db_pool, clip_id, VELO)

    async def fails():
        raise error

    desk.during = fails
    assert await correct_next(db_pool)
    if tried > 1:  # not at once: the storage may be out for a moment
        assert not await correct_next(db_pool)
        monkeypatch.setattr(corrections, "AGAIN_AFTER", -1)
        await db_pool.execute("update clip_words set claimed_at = claimed_at - interval '10 s'")
    while await correct_next(db_pool):
        pass
    after, _, words = await state(db_pool, clip_id)
    assert after == before and desk.stored() == files and len(desk.made) == tried
    assert words["asked"] == words["made"] == "{}" and words["failed_at"] is not None
    # and the next one is made
    desk.during = None
    await ask(db_pool, clip_id, VELO)
    await correct_next(db_pool)
    _, _, words = await state(db_pool, clip_id)
    assert words["renders"] == 1 and words["failed_at"] is None


async def test_a_letter_we_cannot_draw_is_refused_and_not_drawn_as_a_box(db_pool, account, desk):
    clip_id = await delivered(db_pool, account, desk)
    await ask(db_pool, clip_id, {"4": "Vélo \U0001fffe"})
    assert await correct_next(db_pool)
    _, _, words = await state(db_pool, clip_id)
    assert not desk.made and words["failed_at"] is not None and words["asked"] == "{}"


async def test_a_word_asked_while_the_film_is_made_is_in_the_next_film(db_pool, account, desk):
    clip_id = await delivered(db_pool, account, desk)
    await ask(db_pool, clip_id, {"4": "ont"})

    async def another():
        desk.during = None
        await ask(db_pool, clip_id, {"4": "ont", **VELO})

    desk.during = another
    assert await correct_next(db_pool) and await correct_next(db_pool)
    assert not await correct_next(db_pool)
    _, (new, _), words = await state(db_pool, clip_id)
    assert words["renders"] == 2 and json.loads(words["made"]) == {"4": "ont", **VELO}
    assert "Chez Vélomiro ont" in new["transcript_excerpt"]


async def test_a_correction_asked_after_the_one_that_fails_is_still_tried(db_pool, account, desk):
    clip_id = await delivered(db_pool, account, desk)
    await ask(db_pool, clip_id, {"4": "x" * 90})

    async def another():
        desk.during = None
        await ask(db_pool, clip_id, {"4": "ont"})
        raise ClipRejected("timeline_refused:text_too_long")

    desk.during = another
    await correct_next(db_pool)
    _, _, words = await state(db_pool, clip_id)
    assert words["failed_at"] is None and json.loads(words["asked"]) == {"4": "ont"}
    await correct_next(db_pool)
    assert (await state(db_pool, clip_id))[2]["renders"] == 1


async def test_a_clip_deleted_meanwhile_leaves_no_file(db_pool, account, desk):
    clip_id = await delivered(db_pool, account, desk)
    files = desk.stored()
    await ask(db_pool, clip_id, VELO)

    async def deleted():
        await db_pool.execute("delete from clips where id = $1", clip_id)

    desk.during = deleted
    assert await correct_next(db_pool) is True
    assert desk.stored() == files
    assert await db_pool.fetchval("select count(*) from clip_words") == 0


async def test_a_worker_that_stops_gives_the_correction_back(db_pool, account, desk):
    clip_id = await delivered(db_pool, account, desk)
    before, _, _ = await state(db_pool, clip_id)
    await ask(db_pool, clip_id, VELO)
    begun = asyncio.Event()

    async def forever():
        begun.set()
        await asyncio.sleep(3600)

    desk.during = forever
    work = asyncio.create_task(keep_correcting(db_pool, asyncio.Event()))
    await begun.wait()
    work.cancel()
    with pytest.raises(asyncio.CancelledError):
        await work
    after, _, words = await state(db_pool, clip_id)
    assert after == before and (words["claimed_at"], words["tries"]) == (None, 0)
    desk.during = None
    assert await correct_next(db_pool) and (await state(db_pool, clip_id))[2]["renders"] == 1


async def test_a_worker_killed_in_the_middle_is_replaced_and_cannot_publish(
    db_pool, account, desk
):
    clip_id = await delivered(db_pool, account, desk)
    await ask(db_pool, clip_id, VELO)
    stop = asyncio.Event()

    async def taken_over():
        """It is thought dead, and it is only slow: another desk opens and makes the film."""
        desk.during = None
        other = asyncio.create_task(keep_correcting(db_pool, stop))
        while not (await state(db_pool, clip_id))[2]["renders"]:
            await asyncio.sleep(0.02)
        stop.set()
        await other

    desk.during = taken_over
    assert await correct_next(db_pool) is True
    _, (new, _), words = await state(db_pool, clip_id)
    assert words["renders"] == 1 and (desk.files / new["r2_key"]).is_file()


async def test_a_correction_that_kills_the_worker_is_given_up(db_pool, account, desk):
    clip_id = await delivered(db_pool, account, desk)
    await ask(db_pool, clip_id, VELO)
    await db_pool.execute(
        "update clip_words set tries = 3, claimed_at = now() - interval '16 minutes'")
    assert await correct_next(db_pool) is True
    _, _, words = await state(db_pool, clip_id)
    assert not desk.made and words["failed_at"] is not None and words["asked"] == "{}"


async def test_what_was_asked_first_is_made_first(db_pool, account, desk):
    clip_id = await delivered(db_pool, account, desk)
    await ask(db_pool, clip_id, {"4": "deux"}, version=2)
    await ask(db_pool, clip_id, {"4": "un"}, version=1)
    while await correct_next(db_pool):
        pass
    assert [words[4] for words in desk.made] == ["deux", "un"]


async def test_after_thirty_days_only_the_film_in_use_is_left(db_pool, account, desk):
    clip_id = await delivered(db_pool, account, desk)
    await ask(db_pool, clip_id, VELO)
    await correct_next(db_pool)
    _, (new, other), _ = await state(db_pool, clip_id)
    files = desk.stored()
    await forget_old_rushes(db_pool)
    assert desk.stored() == files
    await db_pool.execute(
        "update clip_words set kept_until = now() - interval '1 minute' where version = 1")
    await ask(db_pool, clip_id, {**VELO, "4": "ont"})  # asked in time: it is made first
    await forget_old_rushes(db_pool)
    assert desk.stored() == files
    assert await correct_next(db_pool)
    _, (new, other), _ = await state(db_pool, clip_id)
    files = desk.stored()
    await forget_old_rushes(db_pool)
    gone = set(files) - set(desk.stored())
    assert sorted(path.split("/")[-1] for path in gone) == [
        "0-1.jpg", "0-1.jpg", "0-1.mp4", "0-1.mp4", "1.mp4"]
    assert {new["r2_key"], other["r2_key"], "rushes/2.mp4"} <= set(desk.stored())
    _, _, words = await state(db_pool, clip_id)
    assert words["rushes_key"] is None and words["asked"] == words["made"]


async def test_the_rules_of_the_campaign_are_read_again(db_pool, account, desk):
    clip_id = await delivered(db_pool, account, desk)
    never = {"brief": "Ne dites jamais Velo", "kind": "clip", "words": ["Velo"]}
    await db_pool.execute("update jobs set posting_rules = $1", json.dumps([never]))
    await db_pool.execute(
        "update clips set versions = jsonb_set(versions, '{0,checks}', $2) where id = $1",
        clip_id, json.dumps([{**never, "verdict": "broken"}]))
    await ask(db_pool, clip_id, VELO)
    assert await correct_next(db_pool)
    _, (new, other), _ = await state(db_pool, clip_id)
    assert new["checks"] == [{**never, "verdict": "yours", "words": []}]
    assert "checks" not in other
    await ask(db_pool, clip_id, {})
    assert await correct_next(db_pool)
    _, (back, _), _ = await state(db_pool, clip_id)
    assert back["checks"][0]["verdict"] == "broken"


async def test_a_file_that_will_not_go_holds_no_correction_back(
    db_pool, account, desk, monkeypatch
):
    clip_id = await delivered(db_pool, account, desk)
    await db_pool.execute("update clip_words set kept_until = now() - interval '1 minute'")
    await ask(db_pool, clip_id, VELO)

    def refused(_):
        raise PermissionError

    monkeypatch.setattr(corrections, "delete_file", refused)
    monkeypatch.setattr(corrections, "AFTER_A_FAILURE", 0.0)
    stop = asyncio.Event()
    at_work = asyncio.create_task(keep_correcting(db_pool, stop))
    async with asyncio.timeout(10):
        while (await state(db_pool, clip_id))[2]["renders"] == 0:
            await asyncio.sleep(0.02)
    stop.set()
    await at_work


async def test_the_rushes_of_a_closed_account_do_not_stay(db_pool, account, desk):
    await delivered(db_pool, account, desk)
    files = desk.stored()
    rushes = [path for path in files if path.startswith("rushes/")]
    assert rushes
    (desk.files / "rushes/being-made.mp4").write_bytes(b"rushes")  # its clip is not written down yet
    for path in rushes:
        os.utime(desk.files / path, (time.time() - 2 * 86400,) * 2)
    await forget_old_rushes(db_pool)
    assert set(desk.stored()) == {*files, "rushes/being-made.mp4"}
    await db_pool.execute("delete from auth.users where id = $1", account[0])
    await forget_old_rushes(db_pool)
    assert set(desk.stored()) == {*files, "rushes/being-made.mp4"} - {*rushes}


async def test_a_browser_reads_the_words_of_its_owner_and_not_where_the_files_are(
    db_pool, account, desk
):
    await delivered(db_pool, account, desk)
    stranger = uuid4()
    async with db_pool.acquire() as conn:
        for who, seen in ((account[0], 2), (stranger, 0)):
            async with conn.transaction():
                await conn.execute("set local role authenticated")
                await conn.execute(
                    "select set_config('request.jwt.claim.sub', $1, true)", str(who))
                rows = await conn.fetch(
                    """select clip_id, version, words, asked, made, renders, failed_at, kept_until
                         from clip_words""")
                assert len(rows) == seen
        for refused in ("select rushes_key from clip_words", "select * from clip_words",
                        "update clip_words set asked = '{}'", "delete from clip_words"):
            with pytest.raises(Exception, match="permission denied"):
                async with conn.transaction():
                    await conn.execute("set local role authenticated")
                    await conn.execute(refused)
