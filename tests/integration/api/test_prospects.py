"""Winning a client: one row per person, one clip of their video, and nothing that leaves alone."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from app.auth import CurrentUser, current_user
from app.rate_limit import limiter
from app.routers import prospects as router
from app.services import jobs, prospects
from fastapi import FastAPI, Request
from test_clip_versions import saved_clip

pytestmark = pytest.mark.asyncio

NOLWA = {"profile": "https://www.twitch.tv/nolwa_live", "video": "https://youtu.be/aaaaaaaaaaa"}
DONE = "https://www.youtube.com/watch?v=abcdefghijk"
SOHAN = {"name": "Sohan", "does": "je monte des clips pour des streamers"}


@pytest.fixture
def allowed(monkeypatch):
    said = SimpleNamespace(prospects_for="everyone")
    monkeypatch.setattr(router, "get_settings", lambda: said)
    return said


@pytest.fixture
def ask(db_pool, account, allowed, monkeypatch):
    """What a page sends to the real routes, signed in as the account of the test, or ``who``."""
    monkeypatch.setattr(jobs.queue_svc, "enqueue_job", AsyncMock())
    monkeypatch.setattr(router.billing_svc, "refresh_if_behind", AsyncMock())
    monkeypatch.setattr(limiter, "enabled", False)
    monkeypatch.setattr(router, "get_pool", lambda: db_pool)
    app = FastAPI()
    app.state.limiter = limiter
    app.include_router(router.router)

    async def ask(method, path, body=None, *, who=account[0]):
        def signed_in(request: Request) -> CurrentUser:
            request.state.user_id = str(who)
            return CurrentUser(str(who), None, "authenticated")

        app.dependency_overrides[current_user] = signed_in
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://api") as client:
            return await client.request(method, f"/prospects{path}", json=body)

    return ask


async def test_a_profile_and_a_video_make_one_clip_with_a_goal(db_pool, ask):
    said = await ask("POST", "", NOLWA)
    assert said.status_code == 201, said.text
    made = said.json()
    assert (made["profile"], made["network"], made["state"], made["close"]) == (
        "https://twitch.tv/nolwa_live", "other", "open", True,
    )
    row = await db_pool.fetchrow(
        """select j.target_clip_count, c.goal, c.origin from jobs j
             join campaigns c on c.id = j.campaign_id where j.id = $1::uuid""",
        made["job_id"],
    )
    assert tuple(row) == (1, prospects.GOAL, "video")
    assert len(prospects.GOAL) <= 400  # what a campaign may hold


@pytest.mark.parametrize(
    ("said", "address", "network"),
    [
        ("instagram.com/nolwa.live/?hl=fr", "https://instagram.com/nolwa.live", "instagram"),
        ("https://www.tiktok.com/@nolwa/video/77?is=1", "https://tiktok.com/@nolwa", "tiktok"),
        ("https://twitter.com/Nolwa/status/1", "https://twitter.com/Nolwa", "x"),
        ("https://fr.linkedin.com/in/claire-aubert/", "https://fr.linkedin.com/in/claire-aubert",
         "linkedin"),
        ("https://www.youtube.com/@nolwa/videos", "https://youtube.com/@nolwa", "email"),
        ("https://youtube.com/channel/UCabc/about", "https://youtube.com/channel/UCabc", "email"),
        ("contact@nolwa.example", "contact@nolwa.example", "email"),
        ("https://nolwa.example/contact", "https://nolwa.example/contact", "other"),
        ("https://www.facebook.com/profile.php?id=100001&sk=about",
         "https://facebook.com/profile.php?id=100001", "other"),
        ("https://facebook.com/people/Nolwa-K/61550001/?sk=reels",
         "https://facebook.com/people/Nolwa-K/61550001", "other"),
        ("https://www.snapchat.com/add/nolwa?share=1", "https://snapchat.com/add/nolwa", "other"),
        ("https://open.spotify.com/intl-fr/show/4rOoJ6?si=x",
         "https://open.spotify.com/show/4rOoJ6", "other"),
        ("https://studio.example/equipe/nolwa", "https://studio.example/equipe/nolwa", "other"),
    ],
)
async def test_the_address_people_paste_is_understood(said, address, network):
    assert prospects.profile_of(said)[::2] == (address, network)


@pytest.mark.parametrize(
    ("said", "code"),
    [
        ("Nolwa", "unknown_profile"),
        ("https://instagram.com", "unknown_profile"),
        ("javascript:alert(1)", "unknown_profile"),
        ("https://user:pass@instagram.com/nolwa", "unknown_profile"),
        ("https://www.youtube.com/watch?v=aaaaaaaaaaa", "profile_is_a_video"),
        ("https://youtu.be/aaaaaaaaaaa", "profile_is_a_video"),
        ("https://www.youtube.com/shorts/aaaaaaaaaaa", "profile_is_a_video"),
        ("https://www.instagram.com/reel/AAA/", "profile_is_a_video"),
        ("https://www.twitch.tv/videos/1234", "profile_is_a_video"),
        ("https://www.facebook.com/profile.php", "unknown_profile"),
        ("https://[nolwa", "unknown_profile"),
        ("https://nolwa.example/" + "a" * 400, "unknown_profile"),
        ("a" * 200 + "@nolwa.example", "unknown_profile"),
    ],
)
async def test_what_is_no_profile_is_said_before_anything_is_made(db_pool, ask, said, code):
    answer = await ask("POST", "", {**NOLWA, "profile": said})
    assert (answer.status_code, answer.json()["detail"]["code"]) == (422, code)
    assert await db_pool.fetchval("select count(*) from jobs") == 0


async def test_a_video_that_is_no_address_is_said_too(db_pool, ask):
    answer = await ask("POST", "", {**NOLWA, "video": "https://[nolwa"})
    assert answer.json()["detail"]["code"] == "unsupported_source"
    assert await db_pool.fetchval("select count(*) from jobs") == 0


async def test_the_same_person_asked_twice_at_once_has_one_video(db_pool, ask):
    both = await asyncio.gather(*(ask("POST", "", NOLWA) for _ in range(2)))
    assert {one.status_code for one in both} <= {201, 409}
    assert await db_pool.fetchval("select count(*) from jobs") == 1
    assert await db_pool.fetchval("select count(*) from prospects") == 1


async def test_the_same_person_twice_opens_the_one_we_have(db_pool, ask):
    first = (await ask("POST", "", NOLWA)).json()
    again = await ask(
        "POST", "", {"profile": "TWITCH.TV/Nolwa_Live/about", "video": "https://youtu.be/bbbbbbbbbbb"}
    )
    assert again.status_code == 409
    assert again.json()["detail"]["prospect_id"] == first["id"]
    assert await db_pool.fetchval("select count(*) from jobs") == 1  # no clip was paid for


async def test_a_video_already_made_is_not_made_again(db_pool, account, ask):
    job_id, _ = await saved_clip(db_pool, account)
    await db_pool.execute("update jobs set source_url = $1 where id = $2::uuid", DONE, job_id)
    made = (await ask("POST", "", {**NOLWA, "video": "https://youtu.be/abcdefghijk?si=x"})).json()
    assert made["job_id"] == job_id
    assert await db_pool.fetchval("select count(*) from jobs") == 1


async def test_several_people_in_a_row_and_their_videos_wait_their_turn(
    db_pool, ask, monkeypatch
):
    links = [f"https://youtu.be/{letter * 11}" for letter in "abcd"]
    for n, link in enumerate(links[:3]):
        said = await ask("POST", "", {"profile": f"twitch.tv/person{n}", "video": link})
        assert said.status_code == 201, said.text
    rows = await db_pool.fetch(
        "select status, series_id, series_position from jobs order by queued_at"
    )
    assert [row["status"] for row in rows] == ["queued"] * 3
    # The first one goes to the queue of everybody, the next ones behind it, each on its own.
    assert rows[0]["series_id"] is None and len({row["series_id"] for row in rows}) == 3
    assert [row["series_position"] for row in rows] == [None, 0, 0]
    # One clip is kept for each of those that wait.
    await db_pool.execute("update credit_ledger set delta = 3")
    last = await ask("POST", "", {"profile": "twitch.tv/person3", "video": links[3]})
    assert last.json()["detail"]["code"] == "insufficient_credits"
    await db_pool.execute("update credit_ledger set delta = 30")
    monkeypatch.setattr(jobs, "IN_LINE", 2)
    last = await ask("POST", "", {"profile": "twitch.tv/person3", "video": links[3]})
    assert last.json()["detail"]["code"] == "concurrent_jobs_exceeded"


async def test_a_refused_video_leaves_nobody_in_the_list(db_pool, account, ask):
    await db_pool.execute("delete from credit_ledger where user_id = $1", account[0])
    answer = await ask("POST", "", NOLWA)
    assert (answer.status_code, answer.json()["detail"]["code"]) == (422, "insufficient_credits")
    assert await db_pool.fetchval("select count(*) from prospects") == 0


async def _written(db_pool) -> None:
    """What the worker does with every message that waits."""
    await db_pool.execute(
        "update prospect_letters set status = 'ready', letters = $1 where status = 'waiting'",
        json.dumps([{"text": "a"}, {"text": "b"}]),
    )


async def test_a_message_needs_somebody_who_writes_it(db_pool, ask):
    made = (await ask("POST", "", NOLWA)).json()
    path = f"/{made['id']}/letters"
    refused = await ask("POST", path, {"network": "instagram"})
    assert (refused.status_code, refused.json()["detail"]["code"]) == (422, "who_are_you")
    assert (await ask("PUT", "/sender", SOHAN)).status_code == 204
    first = await ask("POST", path, {"network": "instagram"})
    assert first.status_code == 202
    # Asked again before it is written: the same one, as it was asked last.
    for asked in ({"network": "instagram", "wish": "plus court"}, {"network": "email"}):
        assert (await ask("POST", path, asked)).json() == first.json()
    rows = await db_pool.fetch("select network, wish, status from prospect_letters")
    assert [tuple(row) for row in rows] == [("email", "", "waiting")]
    # Once it is written, what is asked next is another message.
    await _written(db_pool)
    assert (await ask("POST", path, {"network": "x"})).json() != first.json()


async def test_the_day_has_an_end(db_pool, account, ask, monkeypatch):
    monkeypatch.setattr(prospects, "LETTERS_PER_DAY", 2)
    made = (await ask("POST", "", NOLWA)).json()
    await ask("PUT", "/sender", SOHAN)
    for network in ("email", "x"):
        await ask("POST", f"/{made['id']}/letters", {"network": network})
        await _written(db_pool)
    late = await ask("POST", f"/{made['id']}/letters", {"network": "discord"})
    assert (late.status_code, late.json()["detail"]["code"]) == (429, "too_many_letters")


async def test_a_day_has_an_end_for_everybody_together_too(db_pool, account, ask, monkeypatch):
    monkeypatch.setattr(prospects, "LETTERS_PER_DAY_OF_ALL", 1)
    made = (await ask("POST", "", NOLWA)).json()
    await ask("PUT", "/sender", SOHAN)
    other = await db_pool.fetchval(
        "insert into auth.users (id, email) values ($1, 'other@example.com') returning id", uuid4())
    await db_pool.execute(
        """insert into prospect_letters (user_id, kind, network, status)
           values ($1, 'first', 'email', 'failed')""", other)
    full = await ask("POST", f"/{made['id']}/letters", {"network": "email"})
    assert (full.status_code, full.json()["detail"]["code"]) == (429, "letters_full")


@pytest.mark.parametrize(
    ("network", "due"), [("email", "2026-12-31"), ("instagram", None), ("linkedin", None)]
)
async def test_a_reminder_only_where_a_second_message_can_arrive(ask, network, due):
    made = (await ask("POST", "", NOLWA)).json()
    body = {"network": network, "today": "2026-12-28"}
    noted = (await ask("POST", f"/{made['id']}/sent", body)).json()
    assert (noted["state"], noted["sent_count"], noted["remind_on"]) == ("sent", 1, due)
    # One reminder, never two.
    noted = (await ask("POST", f"/{made['id']}/sent", body)).json()
    assert (noted["sent_count"], noted["remind_on"]) == (2, None)


async def test_an_answer_ends_the_reminder(ask):
    made = (await ask("POST", "", NOLWA)).json()
    await ask("POST", f"/{made['id']}/sent", {"network": "email", "today": "2026-12-28"})
    noted = (await ask("PATCH", f"/{made['id']}", {"state": "no"})).json()
    assert (noted["state"], noted["remind_on"]) == ("no", None)


async def test_what_the_account_corrects_is_kept_and_the_rest_stays(ask):
    made = (await ask("POST", "", NOLWA)).json()
    noted = (await ask("PATCH", f"/{made['id']}", {"name": " Nolwa  B. ", "close": False})).json()
    assert (noted["name"], noted["close"], noted["network"]) == ("Nolwa B.", False, "other")
    assert (await ask("PATCH", f"/{made['id']}", {"profile": "x"})).status_code == 422


async def test_the_address_found_on_their_channel_is_kept(ask):
    made = (await ask("POST", "", {**NOLWA, "profile": "youtube.com/@nolwa"})).json()
    path = f"/{made['id']}"
    assert (made["network"], made["address"]) == ("email", "")
    noted = (await ask("PATCH", path, {"address": " nolwa@example.com "})).json()
    assert noted["address"] == "nolwa@example.com"
    # It opens a letter in the mailbox of the account: nothing in it may add somebody else.
    for wrong in ("nolwa", "a@example.com?bcc=b@example.com", "a@example.com, b@example.com"):
        assert (await ask("PATCH", path, {"address": wrong})).status_code == 422, wrong
    assert (await ask("PATCH", path, {"address": ""})).json()["address"] == ""


async def test_an_edited_message_is_the_one_we_keep(db_pool, account, ask):
    made = (await ask("POST", "", NOLWA)).json()
    await ask("PUT", "/sender", SOHAN)
    letter = (await ask("POST", f"/{made['id']}/letters", {"network": "x"})).json()["id"]
    said = {"at": 1, "text": "Salut Nolwa.\n\nJ'ai un clip pour toi."}
    assert (await ask("PATCH", f"/letters/{letter}", said)).status_code == 404  # nothing yet
    await db_pool.execute(
        "update prospect_letters set status = 'ready', letters = $1", json.dumps([{"text": "a"}, {"text": "b"}])
    )
    assert (await ask("PATCH", f"/letters/{letter}", said)).status_code == 204
    kept = json.loads(await db_pool.fetchval("select letters from prospect_letters"))
    assert kept == [{"text": "a"}, {"text": said["text"], "subject": "", "edited": True}]
    assert (await ask("PATCH", f"/letters/{letter}", {**said, "at": 2})).status_code == 404


async def test_the_message_that_left_is_marked_and_stays_marked(db_pool, ask):
    made = (await ask("POST", "", NOLWA)).json()
    await ask("PUT", "/sender", SOHAN)
    letter = (await ask("POST", f"/{made['id']}/letters", {"network": "x"})).json()["id"]
    await db_pool.execute(
        "update prospect_letters set status = 'ready', letters = $1",
        json.dumps([{"text": "a"}, {"text": "b"}]),
    )
    left = {"network": "x", "today": "2026-12-28", "at": 1}
    # The message of somebody else is not touched, and nothing is refused: a message did leave.
    assert (await ask("POST", f"/{made['id']}/sent", {**left, "letter_id": str(uuid4())})).json()
    assert (await ask("POST", f"/{made['id']}/sent", {**left, "letter_id": letter})).json()
    await ask("PATCH", f"/letters/{letter}", {"at": 1, "text": "c"})
    kept = json.loads(await db_pool.fetchval("select letters from prospect_letters"))
    assert kept == [
        {"text": "a"}, {"text": "c", "subject": "", "edited": True, "sent": True},
    ]


async def test_said_twice_of_the_same_message_it_left_once(db_pool, ask):
    made = (await ask("POST", "", NOLWA)).json()
    await ask("PUT", "/sender", SOHAN)
    letter = (await ask("POST", f"/{made['id']}/letters", {"network": "x"})).json()["id"]
    await _written(db_pool)
    left = {"network": "x", "today": "2026-12-28", "at": 0, "letter_id": letter}
    said = await asyncio.gather(*(ask("POST", f"/{made['id']}/sent", left) for _ in range(3)))
    assert [(one.json()["sent_count"], one.json()["remind_on"]) for one in said] == [
        (1, "2026-12-31")] * 3


@pytest.mark.parametrize(("kind", "brought"), [("first", 2), ("again", 1)])
async def test_a_first_message_brings_the_version_chosen_since(db_pool, account, ask, kind, brought):
    video, clip = await saved_clip(db_pool, account)
    made = (await ask("POST", "", NOLWA)).json()
    await db_pool.execute("update prospects set job_id = $1", video)
    letter = await db_pool.fetchval(
        """insert into prospect_letters
             (prospect_id, user_id, kind, network, status, letters, clip_id, version)
           values ($1, $2, $3, 'discord', 'ready', '[{"text": "a"}]', $4, 1) returning id""",
        made["id"], account[0], kind, clip,
    )
    await db_pool.execute("update clips set chosen_version = 2 where id = $1", clip)
    left = {"network": "discord", "today": "2026-12-28", "letter_id": str(letter)}
    assert (await ask("POST", f"/{made['id']}/sent", left)).status_code == 200
    assert await db_pool.fetchval("select version from prospect_letters") == brought


async def test_said_too_soon_a_message_goes_back_to_be_sent(db_pool, ask):
    made = (await ask("POST", "", NOLWA)).json()
    await ask("PUT", "/sender", SOHAN)
    letters = []
    for network in ("x", "email"):
        said = await ask("POST", f"/{made['id']}/letters", {"network": network})
        letters.append(said.json()["id"])
        await _written(db_pool)
    for letter in letters:
        left = {"network": "x", "today": "2026-12-28", "at": 1, "letter_id": letter}
        await ask("POST", f"/{made['id']}/sent", left)
    assert (await ask("DELETE", f"/{made['id']}/sent/{uuid4()}")).status_code == 404
    back = (await ask("DELETE", f"/{made['id']}/sent/{letters[1]}")).json()
    assert (back["state"], back["sent_count"], back["remind_on"]) == ("sent", 1, None)
    back = (await ask("DELETE", f"/{made['id']}/sent/{letters[0]}")).json()
    assert (back["state"], back["sent_count"], back["sent_at"]) == ("open", 0, None)
    kept = await db_pool.fetch("select letters from prospect_letters")
    assert [json.loads(row["letters"]) for row in kept] == [[{"text": "a"}, {"text": "b"}]] * 2
    # Pressed twice: there is nothing left to take back.
    assert (await ask("DELETE", f"/{made['id']}/sent/{letters[0]}")).status_code == 404


async def test_another_of_their_videos_takes_the_place_of_the_first(db_pool, account, ask):
    made = (await ask("POST", "", NOLWA)).json()
    await ask("PUT", "/sender", SOHAN)
    # One left, one was written and stayed, one waits for the clip.
    for state in ("sent", "stayed", "waits"):
        letter = await db_pool.fetchval(
            """insert into prospect_letters (prospect_id, user_id, kind, network, wish)
               values ($1, $2, 'first', 'x', $3) returning id""",
            made["id"], account[0], state,
        )
        if state != "waits":
            await db_pool.execute(
                "update prospect_letters set status = 'ready', letters = $2 where id = $1",
                letter, json.dumps([{"text": state}]),
            )
        if state == "sent":
            left = {"network": "x", "today": "2026-12-28", "letter_id": str(letter)}
            await ask("POST", f"/{made['id']}/sent", left)
    path = f"/{made['id']}/video"
    assert (await ask("PUT", path, {"video": "youtube.com/@nolwa"})).status_code == 422
    changed = await ask("PUT", path, {"video": "https://youtu.be/bbbbbbbbbbb"})
    assert changed.status_code == 200 and changed.json()["job_id"] != made["job_id"]
    kept = await db_pool.fetch(
        "select wish from prospect_letters where prospect_id is not null order by asked_at")
    assert [row["wish"] for row in kept] == ["sent", "waits"]
    assert (await ask("PUT", path, {"video": NOLWA["video"]}, who=uuid4())).status_code == 404


async def test_a_reply_needs_what_they_answered(db_pool, ask):
    made = (await ask("POST", "", NOLWA)).json()
    await ask("PUT", "/sender", SOHAN)
    path = f"/{made['id']}/letters"
    refused = await ask("POST", path, {"kind": "reply", "network": "x"})
    assert (refused.status_code, refused.json()["detail"]["code"]) == (422, "answer_missing")
    for answer in ("oui", " Tu prends\n combien ? "):
        asked = await ask("POST", path, {"kind": "reply", "network": "x", "answer": answer})
        assert asked.status_code == 202
    assert await db_pool.fetchval("select answer from prospect_letters") == "Tu prends combien ?"


async def test_only_a_clip_of_their_video_goes_with_the_messages(db_pool, account, ask):
    video, clip = await saved_clip(db_pool, account)
    _, stranger = await saved_clip(db_pool, account)
    made = (await ask("POST", "", NOLWA)).json()
    assert (made["clip_id"], made["alone"]) == (None, False)
    await db_pool.execute("update prospects set job_id = $1", video)
    path = f"/{made['id']}"
    assert (await ask("PATCH", path, {"clip_id": stranger})).json()["clip_id"] is None
    noted = (await ask("PATCH", path, {"clip_id": clip, "alone": True})).json()
    assert (noted["clip_id"], noted["alone"]) == (clip, True)


async def test_somebody_forgotten_leaves_with_what_was_written_and_the_clip_stays(db_pool, ask):
    made = (await ask("POST", "", NOLWA)).json()
    await ask("PUT", "/sender", SOHAN)
    await ask("POST", f"/{made['id']}/letters",
              {"kind": "reply", "network": "x", "answer": "Oui", "wish": "plus court"})
    await _written(db_pool)
    assert (await ask("DELETE", f"/{made['id']}")).status_code == 204
    counts = [await db_pool.fetchval(f"select count(*) from {t}")  # noqa: S608
              for t in ("prospects", "jobs")]
    assert counts == [0, 1]
    left = await db_pool.fetchrow("select * from prospect_letters")
    assert [left[k] for k in ("prospect_id", "letters", "wish", "answer", "status")] == [
        None, "[]", "", "", "failed"]


@pytest.mark.parametrize("erased", ["the person", "the messages"])
async def test_erasing_does_not_give_the_day_back(db_pool, ask, monkeypatch, erased):
    monkeypatch.setattr(prospects, "LETTERS_PER_DAY", 2)
    await ask("PUT", "/sender", SOHAN)
    said = []
    made = (await ask("POST", "", NOLWA)).json()
    for _ in range(3):
        said.append((await ask("POST", f"/{made['id']}/letters", {"network": "x"})).status_code)
        await _written(db_pool)
        if erased == "the person":
            await ask("DELETE", f"/{made['id']}")
            made = (await ask("POST", "", NOLWA)).json()
        else:
            again = await ask("PUT", f"/{made['id']}/video", {"video": NOLWA["video"]})
            assert again.status_code == 200
    assert said == [202, 202, 429]


async def test_an_account_that_leaves_takes_everything_along(db_pool, account, ask):
    made = (await ask("POST", "", NOLWA)).json()
    await ask("PUT", "/sender", SOHAN)
    await ask("POST", f"/{made['id']}/letters", {"network": "x"})
    await _written(db_pool)
    await db_pool.execute("delete from auth.users where id = $1", account[0])
    assert await db_pool.fetchval("select count(*) from prospect_letters") == 0


async def test_nobody_touches_the_people_of_another_account(db_pool, ask):
    made = (await ask("POST", "", NOLWA)).json()
    other = uuid4()
    for method, path, body in (
        ("PATCH", f"/{made['id']}", {"name": "x"}),
        ("DELETE", f"/{made['id']}", None),
        ("POST", f"/{made['id']}/sent", {"network": "x", "today": "2026-12-28"}),
        ("DELETE", f"/{made['id']}/sent/{uuid4()}", None),
    ):
        assert (await ask(method, path, body, who=other)).status_code == 404
    assert await db_pool.fetchval("select name from prospects") == ""


async def test_the_tool_does_not_exist_for_an_account_it_is_not_open_to(account, allowed, ask):
    allowed.prospects_for = ""
    assert (await ask("POST", "", NOLWA)).status_code == 404
    allowed.prospects_for = f"{uuid4()}, {account[0]}"
    assert (await ask("POST", "", NOLWA)).status_code == 201
