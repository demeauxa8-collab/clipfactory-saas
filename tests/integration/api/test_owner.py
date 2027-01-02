"""The page of the person who runs the service: who sees it, and what it counts."""

import pytest
import pytest_asyncio
from app import db
from app.auth import CurrentUser
from app.routers import admin
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

pytestmark = pytest.mark.asyncio


@pytest.fixture
def signed_in(monkeypatch, account):
    """Who asks. What they may see is read in the database, as in production."""
    who = {"id": str(account[0])}

    async def current(_request):
        return CurrentUser(who["id"], None, "")

    monkeypatch.setattr("app.auth.current_user", current)
    return who


@pytest_asyncio.fixture
async def http(db_pool, monkeypatch, signed_in):
    for place in (db, admin):
        monkeypatch.setattr(place, "get_pool", lambda: db_pool)
    app = FastAPI()
    app.include_router(admin.router)
    async with AsyncClient(transport=ASGITransport(app), base_url="http://test") as client:
        yield client


async def promote(pool, user_id):
    await pool.execute("update profiles set is_admin = true where user_id = $1", user_id)


async def person(pool, name, *, joined="1 hour", trade=None):
    user_id = await pool.fetchval(
        "insert into auth.users (id, email) values (gen_random_uuid(), $1) returning id",
        f"{name}@example.com")
    await pool.execute(
        "update profiles set created_at = now() - $2::text::interval, trade = $3 where user_id = $1",
        user_id, joined, trade)
    return user_id


async def video(pool, user_id, status="completed", *, ago="1 hour", cost=None, error=None):
    return await pool.fetchval(
        """insert into jobs (user_id, source_url, target_clip_count, credits_estimated, status,
                             queued_at, started_at, total_cost_estimate_cents, error_code)
           values ($1, 'https://youtu.be/abcdefghijk', 3, 1, $2::job_status,
                   now() - $3::text::interval, now() - $3::text::interval, $4, $5) returning id""",
        user_id, status, ago, cost, error)


async def clip(pool, user_id, job_id, *, kept=None, said=None):
    clip_id = await pool.fetchval(
        """insert into clips (job_id, user_id, idx, title, start_seconds, end_seconds, r2_key,
                              versions, chosen_version)
           values ($1, $2, 0, 'Le four', 1, 20, 'a.mp4', '[{}, {}]', $3) returning id""",
        job_id, user_id, kept)
    if said:
        await pool.execute(
            """insert into campaign_feedback (clip_id, user_id, kind)
               values ($1, $2, $3::feedback_kind)""", clip_id, user_id, said)


async def says(pool, user_id, message, status="new"):
    return await pool.fetchval(
        """insert into problem_reports (user_id, message, page, status)
           values ($1, $2, '/app', $3) returning id""", user_id, message, status)


async def look(http, **asked):
    answer = await http.get("/admin/space", params=asked)
    assert answer.status_code == 200, answer.text
    return answer.json()


async def test_only_an_administrator_gets_an_answer(http, db_pool, account):
    report = await says(db_pool, account[0], "Rien ne bouge")
    for ask in (http.get("/admin/space"),
                http.patch(f"/admin/reports/{report}", json={"status": "fixed"}),
                http.put(f"/admin/videos/{account[0]}/settled", json={"settled": True})):
        answer = await ask
        assert (answer.status_code, answer.json()) == (403, {"detail": "admin_required"})
    assert await db_pool.fetchval("select status from problem_reports") == "new"


async def test_nobody_yet(http, db_pool, account):
    await promote(db_pool, account[0])
    seen = await look(http)
    assert [step["people"] for step in seen["path"]] == [0] * 5
    assert (seen["people"], seen["reports"], seen["left_empty"], seen["stuck"]) == ([], [], [], None)
    assert seen["money"]["monthly_cents"] == 0


async def test_each_person_stands_where_they_stopped(http, db_pool, account):
    await promote(db_pool, account[0])  # with a plan: counted nowhere
    await person(db_pool, "signed", joined="9 days")
    sent = await person(db_pool, "sent", trade="agency")
    await video(db_pool, sent, "failed", error="no_speech")
    received = await person(db_pool, "received")
    await clip(db_pool, received, await video(db_pool, received))
    refused = await person(db_pool, "refused")
    await clip(db_pool, refused, await video(db_pool, refused), kept=1, said="bad")
    kept = await person(db_pool, "kept", joined="8 days")
    await clip(db_pool, kept, await video(db_pool, kept), kept=2)
    older = await person(db_pool, "older", joined="8 days")  # before there were two versions
    await clip(db_pool, older, await video(db_pool, older), said="good")
    files = await person(db_pool, "files")  # took the file, chose nothing
    await clip(db_pool, files, await video(db_pool, files))
    await db_pool.execute(
        """insert into analytics_events (user_id, event_name, source)
           values ($1, 'clip_download', 'api')""", files)
    paying = await person(db_pool, "paying")
    await db_pool.execute(
        """insert into subscriptions (user_id, plan_code, status, stripe_subscription_id,
                                      stripe_customer_id)
           values ($1, 'starter', 'active', 'sub_owner', 'cus_owner')""", paying)

    seen = await look(http)
    assert [(s["step"], s["people"], s["stopped"]) for s in seen["path"]] == [
        ("signed", 8, 2), ("sent", 6, 1), ("received", 5, 2), ("kept", 3, 3), ("paying", 1, 0)]
    assert seen["among"] is None
    assert seen["signed_new"] == 5
    assert seen["money"]["monthly_cents"] == await db_pool.fetchval(
        "select price_eur_cents from plan_definitions where code = 'starter'")

    async def among(step):
        answer = await look(http, among=step)
        assert len(answer["people"]) == 8  # the whole list stays
        return {one["email"].split("@")[0] for one in answer["among"]}

    assert await among("signed") == {"signed", "paying"}  # pays, and has sent nothing
    assert await among("sent") == {"sent"}
    assert await among("received") == {"received", "refused"}
    assert await among("kept") == {"kept", "older", "files"}
    assert await among("unpaid") == await among("ending") == set()
    for state, ending, name in (("active", True, "ending"), ("past_due", False, "unpaid")):
        await db_pool.execute(
            "update subscriptions set status = $2, cancel_at_period_end = $3 where user_id = $1",
            paying, state, ending)
        assert await among(name) == {"paying"}
        assert (await look(http))["money"][name] == 1
    assert len(seen["people"]) == 8
    assert (await http.get("/admin/space", params={"among": "paying"})).status_code == 422
    assert [one["email"] for one in seen["left_empty"]] == ["sent@example.com"]
    agency = next(one for one in seen["people"] if one["email"].startswith("sent"))
    assert (agency["trade"], agency["videos"], agency["clips"], agency["step"]) == (
        "agency", 1, 0, "sent")


async def test_who_left_with_nothing_is_their_last_video(http, db_pool, account):
    await promote(db_pool, account[0])
    again = await person(db_pool, "again")
    await video(db_pool, again, "failed", ago="3 hours", error="download_failed")
    await video(db_pool, again, "completed", ago="1 hour")
    old = await person(db_pool, "old", joined="40 days")
    await video(db_pool, old, "failed", ago="20 days", error="download_failed")
    assert (await look(http))["left_empty"] == []


async def test_a_failed_video_dealt_with_leaves_the_list_and_can_come_back(
        http, db_pool, account):
    await promote(db_pool, account[0])
    lost = await person(db_pool, "lost")
    job = await video(db_pool, lost, "failed", error="no_speech")
    # A browser can write an event of its own: it settles nothing.
    await db_pool.execute(
        """insert into analytics_events (user_id, event_name, properties)
           values ($1, 'failed_video_settled', jsonb_build_object('job_id', $2::text))""",
        lost, str(job))
    for settled, left in ((True, 0), (True, 0), (False, 1)):
        answer = await http.put(f"/admin/videos/{job}/settled", json={"settled": settled})
        assert answer.status_code == 204
        assert len((await look(http))["left_empty"]) == left
    nobody = await http.put(f"/admin/videos/{lost}/settled", json={"settled": True})
    assert nobody.status_code == 404


async def test_who_waits_for_a_plan_is_not_a_problem(http, db_pool, account):
    await promote(db_pool, account[0])
    wanting = await person(db_pool, "wanting")
    await says(db_pool, wanting, "Préviens-moi quand Starter ouvre.")
    await says(db_pool, wanting, "Tell me when Pro opens.")
    lost = await person(db_pool, "lost")
    problem = await says(db_pool, lost, "Préviens-moi quand ça marche, le clip est vide.")
    await says(db_pool, lost, "Déjà vu", status="fixed")

    seen = await look(http, among="wanting")
    assert seen["money"]["wanting"] == 1
    assert [one["email"] for one in seen["among"]] == ["wanting@example.com"]
    assert [(one["id"], one["email"]) for one in seen["reports"]] == [(problem, "lost@example.com")]

    filed = await http.patch(f"/admin/reports/{problem}", json={"status": "fixed"})
    assert filed.status_code == 204
    assert (await look(http))["reports"] == []
    assert (await http.patch(f"/admin/reports/{problem}", json={"status": "new"})).status_code == 204
    assert len((await look(http))["reports"]) == 1
    assert (await http.patch("/admin/reports/999999", json={"status": "fixed"})).status_code == 404
    for body in ({}, {"status": "lost"}, {"status": "fixed", "message": "x"}):
        refused = await http.patch(f"/admin/reports/{problem}", json=body)
        assert refused.status_code == 422


async def test_what_the_machines_cost_is_counted_whole(http, db_pool, account):
    await promote(db_pool, account[0])
    await video(db_pool, account[0], ago="0 hours", cost=120)
    somebody = await person(db_pool, "somebody")
    await video(db_pool, somebody, ago="0 hours", cost=35)
    await video(db_pool, somebody, ago="70 days", cost=900)
    await db_pool.execute(
        """insert into prospect_letters (user_id, kind, network, cost_usd)
           values ($1, 'first', 'x', 0.20)""", somebody)
    seen = await look(http)
    assert seen["money"]["ai_cents"] == 175
    assert [one["cost_cents"] for one in seen["videos"]] == [35, 900]


@pytest.mark.parametrize("waits,ago,stuck", [
    (("queued",), "40 minutes", 1),
    (("queued",), "10 minutes", None),
    (("queued", "analyzing"), "40 minutes", None),  # one at a time: the other one waits its turn
    (("rendering",), "3 hours", 1),
])
async def test_a_machine_that_stopped_is_said(http, db_pool, account, waits, ago, stuck):
    await promote(db_pool, account[0])
    for status in waits:
        await video(db_pool, account[0], status, ago=ago)
    seen = (await look(http))["stuck"]
    assert (seen and seen["videos"]) == stuck
