"""An owner puts a word right in a delivered clip: what is taken, what is refused, and what the
worker then finds to do."""

import asyncio
import json
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from app.routers import clips
from app.schemas import WordEdit, WordEdits
from app.services import corrections
from fastapi import HTTPException
from pydantic import ValidationError
from test_clip_versions import me, saved_clip

pytestmark = pytest.mark.asyncio

SAID = ["Velo", "livre", "chez", "Velo,", "la", "nuit."]


@pytest.fixture(autouse=True)
def wiring(db_pool, monkeypatch, account):
    settings = SimpleNamespace(corrections_for=f"{uuid4()}, {account[0]}")
    monkeypatch.setattr(corrections, "get_settings", lambda: settings)
    monkeypatch.setattr(clips, "get_pool", lambda: db_pool)
    monkeypatch.setattr(clips.analytics, "fire_and_forget", lambda coroutine: coroutine.close())
    return settings


async def keep_words(pool, clip_id, texts=SAID, versions=(1, 2)):
    """What the worker keeps at delivery: two words at the top, then what is said."""
    words = [{"kind": "title" if n < 2 else "said", "at": 100 * n, "text": text}
             for n, text in enumerate(texts)]
    for version in versions:
        await pool.execute(
            """insert into clip_words (clip_id, version, user_id, job_id, words, rushes_key,
                                       manifest_key)
               select id, $2, user_id, job_id, $3, 'rushes/0.mp4', 'clips/0.manifest.json'
                 from clips where id = $1""", clip_id, version, json.dumps(words))


@pytest_asyncio.fixture
async def clip_id(db_pool, account):
    _, clip_id = await saved_clip(db_pool, account)
    await keep_words(db_pool, clip_id)
    return clip_id


def edit(clip_id, word, was, becomes, version=1):
    return WordEdit(clip_id=clip_id, version=version, word=word, was=was, becomes=becomes)


async def correct(account, *edits):
    answer = await clips.correct_words.__wrapped__(None, WordEdits(edits=edits), me(account))
    return answer.films


async def refused(account, *edits) -> tuple[int, str]:
    with pytest.raises(HTTPException) as refusal:
        await correct(account, *edits)
    detail = refusal.value.detail
    return refusal.value.status_code, detail if isinstance(detail, str) else detail["code"]


async def kept(pool, clip_id, version=1):
    row = await pool.fetchrow(
        "select * from clip_words where clip_id = $1 and version = $2", UUID(clip_id), version)
    return {**row, "asked": json.loads(row["asked"]), "made": json.loads(row["made"])}


async def test_the_words_wait_for_the_worker_and_the_clip_does_not_change(
    db_pool, account, clip_id
):
    before = await db_pool.fetchrow("select * from clips where id = $1", clip_id)
    credits = await db_pool.fetchval("select sum(delta) from credit_ledger")
    assert await correct(
        account,
        edit(clip_id, 3, "Velo,", "Vélomiro,", version=2),
        edit(clip_id, 0, "Velo", "Vélomiro", version=2),
        edit(clip_id, 0, "Velo", "Vélomiro"),
    ) == 2
    first, second = await kept(db_pool, clip_id), await kept(db_pool, clip_id, 2)
    assert first["asked"] == {"0": "Vélomiro"} and first["made"] == {}
    assert second["asked"] == {"0": "Vélomiro", "3": "Vélomiro,"}
    assert second["asked_at"] < first["asked_at"]  # the one that is watched is made first
    assert first["corrections"] == second["corrections"] == 1
    assert await db_pool.fetchrow("select * from clips where id = $1", clip_id) == before
    assert await db_pool.fetchval("select sum(delta) from credit_ledger") == credits


async def test_two_words_become_one_and_one_goes(db_pool, account, clip_id):
    await correct(account, edit(clip_id, 1, "livre", "roule"), edit(clip_id, 2, "chez", ""))
    await correct(account, edit(clip_id, 1, "roule", "roulera"))
    assert (await kept(db_pool, clip_id))["asked"] == {"1": "roulera", "2": ""}
    # taken away by mistake: it comes back
    await correct(account, edit(clip_id, 2, "", "chez"))
    row = await kept(db_pool, clip_id)
    assert row["asked"] == {"1": "roulera", "2": "chez"} and row["corrections"] == 3


async def test_a_correction_that_failed_can_be_asked_again(db_pool, account, clip_id):
    await db_pool.execute("update clip_words set failed_at = now(), tries = 2")
    await correct(account, edit(clip_id, 0, "Velo", "Vélomiro"))
    row = await kept(db_pool, clip_id)
    assert (row["failed_at"], row["tries"]) == (None, 0)


async def test_a_word_that_changed_meanwhile_is_not_written_over(db_pool, account, clip_id):
    """Two tabs, or two people on one account."""
    one, other = (correct(account, edit(clip_id, 0, "Velo", text)) for text in ("Vélomiro", "Vélo"))
    results = await asyncio.gather(one, other, return_exceptions=True)
    [lost] = [r for r in results if isinstance(r, HTTPException)]
    assert (lost.status_code, lost.detail["code"]) == (409, "words_changed")
    assert (await kept(db_pool, clip_id))["corrections"] == 1
    assert await refused(account, edit(clip_id, 6, "", "x")) == (409, "words_changed")


async def test_a_list_is_taken_whole_or_not_at_all(db_pool, account, clip_id):
    assert await refused(
        account, edit(clip_id, 0, "Velo", "Vélomiro"), edit(clip_id, 0, "Vela", "x", version=2)
    ) == (409, "words_changed")
    assert (await kept(db_pool, clip_id))["asked"] == {}


@pytest.mark.parametrize(("typed", "written"), [
    ("  Vélo\n\tmiro ", "Vélo miro"),
    ("Ve\u0301lo", "Vélo"),
    ("\u202eorimoleV\u202c\u200b\x07\ufeff", "orimoleV"),
    ("Vélo 👩\u200d🚀", "Vélo 👩\u200d🚀"),
    ("<b>Vélo</b>", "<b>Vélo</b>"),
    (r"{\fs200}Vélo\N", r"{\fs200}Vélo\N"),
    ("Vélo\x00miro\ud83d", "Vélomiro"),
])
async def test_what_is_typed_is_text_and_nothing_else(db_pool, account, clip_id, typed, written):
    await correct(account, edit(clip_id, 0, "Velo", typed))
    assert (await kept(db_pool, clip_id))["asked"] == {"0": written}


@pytest.mark.parametrize(("typed", "code"), [
    ("\u200b", "word_unreadable"), (" ", "word_unreadable"), ("…!", "word_unreadable"),
    ("a" * 41, "word_too_long")])
async def test_what_cannot_be_written_is_refused(db_pool, account, clip_id, typed, code):
    assert await refused(account, edit(clip_id, 0, "Velo", typed)) == (409, code)
    assert (await kept(db_pool, clip_id))["asked"] == {}


async def test_the_top_stays_as_short_as_the_renderer_takes(db_pool, account):
    _, clip_id = await saved_clip(db_pool, account)
    await keep_words(db_pool, clip_id, ["a" * 80, "b" * 60, "c"])
    assert await correct(account, edit(clip_id, 1, "b" * 60, "b" * 40)) == 1
    assert await refused(account, edit(clip_id, 0, "a" * 80, "é" * 41)) == (409, "word_too_long")
    await db_pool.execute("delete from clip_words")
    await keep_words(db_pool, clip_id, ["a" * 130, "b", "c"])
    assert await refused(account, edit(clip_id, 1, "b", "é" * 30)) == (409, "word_too_long")


async def test_a_clip_is_corrected_twenty_times_at_most(db_pool, account, clip_id):
    await db_pool.execute("update clip_words set corrections = 19 where version = 1")
    await correct(account, edit(clip_id, 0, "Velo", "Vélomiro"))
    assert await refused(account, edit(clip_id, 1, "livre", "x")) == (409, "words_ceiling")
    assert await correct(account, edit(clip_id, 1, "livre", "x", version=2)) == 1


@pytest.mark.parametrize("change", ["kept_until = now()", "rushes_key = null"])
async def test_after_thirty_days_a_clip_stays_as_it_is(db_pool, account, clip_id, change):
    await db_pool.execute(f"update clip_words set {change}")
    assert await refused(account, edit(clip_id, 0, "Velo", "x")) == (409, "words_closed")


async def test_nobody_touches_the_clip_of_somebody_else(db_pool, account, clip_id, wiring):
    wiring.corrections_for = "everyone"
    stranger = (uuid4(), None)
    assert await refused(stranger, edit(clip_id, 0, "Velo", "x")) == (404, "clip_not_found")
    assert await refused(stranger, edit(uuid4(), 0, "Velo", "x")) == (404, "clip_not_found")
    assert (await kept(db_pool, clip_id))["asked"] == {}


async def test_a_clip_made_before_has_no_words_to_put_right(db_pool, account):
    _, clip_id = await saved_clip(db_pool, account)
    assert await refused(account, edit(clip_id, 0, "Velo", "x")) == (404, "clip_not_found")


async def test_it_is_closed_until_an_account_is_named(db_pool, account, clip_id, wiring):
    for accounts in ("", " , ", str(uuid4())):
        wiring.corrections_for = accounts
        assert await refused(account, edit(clip_id, 0, "Velo", "x")) == (404, "clip_not_found")


async def test_a_list_has_an_end():
    one = {"clip_id": uuid4(), "version": 1, "word": 0, "was": "a", "becomes": "b"}
    for wrong in ([], [one] * 501, [{**one, "becomes": "x" * 201}], [{**one, "word": -1}]):
        with pytest.raises(ValidationError):
            WordEdits(edits=wrong)
