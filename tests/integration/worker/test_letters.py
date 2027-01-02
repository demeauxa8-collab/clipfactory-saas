"""Who is written to when a video is over: only somebody who left, and once for each absence."""

import asyncio
from types import SimpleNamespace

import asyncpg
import pytest
from app import letters

pytestmark = pytest.mark.asyncio


@pytest.fixture
def post(monkeypatch):
    """The letters that leave, and what the sender answers to them."""
    box = SimpleNamespace(left=[], answer="sent")

    async def send(_settings, to, letter, *, once):
        box.left.append(SimpleNamespace(to=to, once=once, subject=letter.subject, text=letter.text))
        return box.answer

    monkeypatch.setattr(letters, "send", send)
    return box


def settings(**changed):
    return SimpleNamespace(
        **{"accounts_written_to": None, "letters_per_day": 40, "site_url": "https://site.test"}
        | changed
    )


async def visit(pool, account, minutes_ago, **profile):
    """They were last here that long ago."""
    async with pool.acquire() as conn:
        await conn.execute(
            "update profiles set here_at = now() - make_interval(mins => $2) where user_id = $1",
            account[0], minutes_ago,
        )
        for name, value in profile.items():
            await conn.execute(
                f"update profiles set {name} = $2 where user_id = $1", account[0], value
            )


async def video(pool, account, minutes_ago, *, tops=("Le premier", "Le deuxième"), **said):
    """A video that ended that long ago, with a clip for each text."""
    status = said.get("status", "completed")
    async with pool.acquire() as conn:
        job = await conn.fetchval(
            """insert into jobs (user_id, campaign_id, source_url, target_clip_count, source_title,
                                 credits_estimated, status, finished_at, error_code)
               values ($1, $2, 'https://youtu.be/abcdefghijk', 3, $3, 1, $4::text::job_status,
                       case when $5 then now() - make_interval(mins => $6) end,
                       case when $4 = 'failed' then 'no_speech' end) returning id""",
            *account, said.get("title", "Nolwa en live"), status,
            status in ("completed", "failed", "canceled"), minutes_ago,
        )
        for idx, top in enumerate(tops if status == "completed" else ()):
            await conn.execute(
                """insert into clips (job_id, user_id, idx, title, hook_text, start_seconds,
                                      end_seconds, r2_key)
                   values ($1, $2, $3, 'Un titre', $4, 0, 20, 'clips/0-1.mp4')""",
                job, account[0], idx, top,
            )
    return str(job)


async def written_at(pool, account):
    async with pool.acquire() as conn:
        return await conn.fetchval(
            "select written_at from profiles where user_id = $1", account[0]
        )


async def test_somebody_who_left_is_told_once(db_pool, account, post):
    await visit(db_pool, account, 30)
    job = await video(db_pool, account, 5)
    assert await letters.write_one(db_pool, settings()) == "sent"
    [letter] = post.left
    assert (letter.to, letter.subject) == ("test@example.com", "Tes 2 clips sont prêts")
    assert "Nolwa en live" in letter.text and "« Le deuxième »" in letter.text
    assert f"https://site.test/app/jobs/{job}" in letter.text
    # Another video ends: they have not come back, and already know there is something to see.
    await video(db_pool, account, 4)
    assert await letters.write_one(db_pool, settings()) == "nobody"
    # They come, leave, and a new one ends: this is another absence.
    async with db_pool.acquire() as conn:
        await conn.execute(
            "update profiles set written_at = now() - interval '2 hours' where user_id = $1",
            account[0],
        )
    await visit(db_pool, account, 20)
    await video(db_pool, account, 10, title="Le débat du soir")
    assert await letters.write_one(db_pool, settings()) == "sent"
    # It tells what they have not seen: the three that ended after their visit.
    assert post.left[1].subject == "Tes 6 clips sont prêts"
    assert post.left[0].once != post.left[1].once


@pytest.mark.parametrize("here, ended", [
    (0, 5),  # they came after the end
    (30, 1),  # it ended just now: whoever watches says so within a minute
    (30 * 60, 13 * 60),  # a night has gone by
])
async def test_nobody_is_called_back_for_what_they_saw_or_too_late(
    db_pool, account, post, here, ended
):
    await visit(db_pool, account, here)
    await video(db_pool, account, ended)
    assert await letters.write_one(db_pool, settings()) == "nobody"
    assert post.left == []


async def test_an_account_that_never_came_since_the_letters_exist_has_none(
    db_pool, account, post
):
    await video(db_pool, account, 5)
    assert await letters.write_one(db_pool, settings()) == "nobody"


async def test_a_refusal_of_the_letters_is_kept(db_pool, account, post):
    await visit(db_pool, account, 30, letters=False)
    await video(db_pool, account, 5)
    assert await letters.write_one(db_pool, settings()) == "nobody"


@pytest.mark.parametrize("status, outcome", [
    ("failed", "sent"), ("canceled", "nobody"), ("rendering", "nobody"),
])
async def test_a_failure_is_told_and_a_video_they_stopped_is_not(
    db_pool, account, post, status, outcome
):
    await visit(db_pool, account, 30)
    await video(db_pool, account, 5, status=status)
    assert await letters.write_one(db_pool, settings()) == outcome
    assert [letter.subject for letter in post.left] == (
        ["Aucun clip dans « Nolwa en live »"] if outcome == "sent" else []
    )
    if outcome == "sent":
        assert "Personne ne parle dans cette vidéo." in post.left[0].text


async def test_the_letter_is_in_the_language_of_their_pages(db_pool, account, post):
    await visit(db_pool, account, 30, language="en")
    await video(db_pool, account, 5, tops=("Only one",))
    await letters.write_one(db_pool, settings())
    assert post.left[0].subject == "Your clip is ready"


async def test_only_the_accounts_of_the_switch_are_written_to(db_pool, account, post):
    await visit(db_pool, account, 30)
    await video(db_pool, account, 5)
    other = settings(accounts_written_to=["00000000-0000-0000-0000-000000000000"])
    assert await letters.write_one(db_pool, other) == "nobody"
    assert await letters.write_one(
        db_pool, settings(accounts_written_to=[str(account[0])])
    ) == "sent"


async def test_the_day_has_a_ceiling(db_pool, account, post):
    """The links people sign in with leave from the same account, and matter more."""
    await visit(db_pool, account, 30)
    await video(db_pool, account, 5)
    assert await letters.write_one(db_pool, settings(letters_per_day=1)) == "sent"
    await visit(db_pool, account, 30, written_at=None)
    assert await letters.write_one(db_pool, settings(letters_per_day=1)) == "nobody"
    assert await letters.write_one(db_pool, settings(letters_per_day=2)) == "sent"


async def test_only_the_letters_that_left_count_for_the_day(db_pool, account, post):
    await visit(db_pool, account, 30)
    await video(db_pool, account, 5)
    await db_pool.execute(
        "insert into analytics_events (user_id, event_name, source) values ($1, $2, 'web')",
        account[0], letters.SENT,
    )
    assert await letters.write_one(db_pool, settings(letters_per_day=1)) == "sent"


async def test_a_letter_that_could_not_leave_is_tried_again_under_the_same_name(
    db_pool, account, post
):
    await visit(db_pool, account, 30)
    await video(db_pool, account, 5)
    post.answer = "later"
    assert await letters.write_one(db_pool, settings()) == "later"
    assert await written_at(db_pool, account) is None
    post.answer = "sent"
    assert await letters.write_one(db_pool, settings()) == "sent"
    assert post.left[0].once == post.left[1].once
    # One the sender will never take is not asked for again.
    await visit(db_pool, account, 30, written_at=None)
    post.answer = "refused"
    assert await letters.write_one(db_pool, settings()) == "refused"
    assert await letters.write_one(db_pool, settings()) == "nobody"


async def test_two_workers_write_one_letter(db_pool, account, post):
    await visit(db_pool, account, 30)
    await video(db_pool, account, 5)
    outcomes = await asyncio.gather(*(letters.write_one(db_pool, settings()) for _ in range(4)))
    assert sorted(outcomes) == ["nobody"] * 3 + ["sent"]


@pytest.mark.parametrize("db_pool", ["20261231120000_letter_when_it_is_over.sql"], indirect=True)
async def test_the_worker_lives_without_the_migration(db_pool, monkeypatch, post):
    stop, rests = asyncio.Event(), []

    async def rest(_waiting, seconds):
        _waiting.close()
        rests.append(seconds)
        stop.set()

    monkeypatch.setattr(letters.asyncio, "wait_for", rest)
    with pytest.raises(asyncpg.UndefinedColumnError):
        await letters.write_one(db_pool, settings())
    await letters.keep_posting(db_pool, settings(), stop)
    assert rests == [letters.REST_SECONDS]
