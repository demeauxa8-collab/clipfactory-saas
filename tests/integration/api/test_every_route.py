"""Every route answers by its door: the whole application, a signed token, a real database.

A test that calls the function of a route sees neither the answer the route may give, nor its
wiring. A route added to the application and not asked here fails the test.
"""

import asyncio
import hashlib
import hmac
import json
import time
from types import SimpleNamespace
from uuid import uuid4

import httpx
import jwt
import pytest
import pytest_asyncio
import stripe
from app import db
from app.routers import auth
from app.services import analytics, billing, queue, service_state
from app.settings import get_settings
from fastapi.routing import APIRoute
from test_clip_versions import saved_clip
from test_clip_words import keep_words

pytestmark = pytest.mark.asyncio

TOKENS, WEBHOOKS, FILES = "fixture-of-tokens" * 2, "whsec_" + "fixture" * 5, "fixture-of-files" * 2
SETTINGS = {
    "DATABASE_URL": "postgresql://nobody@127.0.0.1:9/none",
    "SUPABASE_URL": "http://127.0.0.1:9",
    "SUPABASE_JWT_SECRET": TOKENS,
    "STRIPE_SECRET_KEY": "sk_test_" + "fixture",
    "STRIPE_WEBHOOK_SECRET": WEBHOOKS,
    "STRIPE_STARTER_PRICE_ID": "price_starter",
    "STORAGE_BACKEND": "local",
    "MEDIA_SIGNING_SECRET": FILES,
    "CORRECTIONS_FOR": "everyone",
    "OPENAI_API_KEY": "fixture",
    "ANTHROPIC_API_KEY": "fixture",
    "TURNSTILE_SECRET_KEY": "fixture",
    "PROSPECTS_FOR": "everyone",
}


class Redis:
    """The worker is ready, and leaves what it is sent in the queue."""

    async def get(self, _key):
        return json.dumps({"state": "ready", "credit": "ok"})

    async def rpush(self, *_said):
        return 1


class Turnstile:
    """Every visitor is a person."""

    def __init__(self, **_options):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_exc):
        pass

    async def post(self, url, *, data):
        return httpx.Response(200, json={"success": True}, request=httpx.Request("POST", url))


@pytest_asyncio.fixture
async def application(db_pool, tmp_path, monkeypatch):
    """What the service runs, but for the four it talks to: Stripe, Supabase, Redis, Turnstile."""
    for name, value in {**SETTINGS, "STORAGE_LOCAL_DIR": str(tmp_path)}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.chdir(tmp_path)  # no .env of a developer here
    get_settings.cache_clear()
    monkeypatch.setattr(db, "_pool", db_pool)
    monkeypatch.setattr(queue, "_redis", Redis())
    monkeypatch.setattr(auth, "httpx", SimpleNamespace(
        AsyncClient=Turnstile, HTTPError=httpx.HTTPError))
    # One event loop per test: the slots must not remember the previous one.
    monkeypatch.setattr(billing, "_stripe_slots", asyncio.Semaphore(billing._STRIPE_SLOTS))
    nothing = SimpleNamespace(data=[])
    for thing, does, answer in (
        (stripe.Customer, "create", SimpleNamespace(id="cus_1")),
        (stripe.Customer, "retrieve", SimpleNamespace(id="cus_1", deleted=False)),
        (stripe.Subscription, "list", nothing),
        (stripe.checkout.Session, "list", nothing),
        (stripe.checkout.Session, "create", SimpleNamespace(id="cs_1", url="https://pay.test/1")),
        (stripe.billing_portal.Session, "create", SimpleNamespace(url="https://portal.test/1")),
    ):
        monkeypatch.setattr(thing, does, lambda *_args, answer=answer, **_kwargs: answer)
    service_state.forget()
    from app.main import create_app  # reads the settings as soon as it is imported

    yield create_app()
    while analytics._background:
        await asyncio.gather(*analytics._background)
    service_state.forget()
    get_settings.cache_clear()


def token(user_id) -> dict[str, str]:
    claims = {"sub": str(user_id), "email": "someone@example.com", "aud": "authenticated",
              "exp": int(time.time()) + 60}
    return {"Authorization": f"Bearer {jwt.encode(claims, TOKENS, 'HS256')}"}


async def in_pieces(body: bytes):
    """A body whose size is not announced."""
    for at in range(0, len(body), 50_000):
        yield body[at : at + 50_000]


@pytest.mark.parametrize("path", ["/jobs", "/campaigns", "/reports", "/events", "/stripe/webhook"])
async def test_a_huge_request_is_refused_before_it_is_read(application, path):
    huge = b'{"name": "' + b"a" * 1_000_000 + b'"}'
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=application), base_url="http://api"
    ) as http:
        for body in (huge, in_pieces(huge)):
            answer = await http.post(path, content=body, headers={
                "content-type": "application/json", "stripe-signature": "t=1,v1=0"})
            assert (answer.status_code, answer.json()["detail"]["code"]) == (
                413, "request_too_large")


async def test_the_largest_requests_we_expect_go_through(application, db_pool, account):
    """An event of Stripe with the longest invoice, signed on its raw bytes; the longest dossier."""
    line = {"id": "il_" + "1" * 24, "description": "é" * 500, "metadata": {
        f"key{n}": "v" * 500 for n in range(50)}}
    event = json.dumps({"id": "evt_long", "object": "event", "type": "invoice.upcoming",
                        "data": {"object": {"id": "in_1", "lines": {"data": [line] * 10}}}},
                       ensure_ascii=False).encode()
    said = {"people": [{"name": "é" * 60, "role": "guest", "voice": "é" * 60, "known_for": "é" * 90,
                        "facts": [{"says": "é" * 260}] * 5}] * 5, "stars": ["é" * 60] * 2,
            "avoid": ["é" * 260] * 8, "words": ["é" * 40] * 12, "audience": "é" * 400}
    assert 250_000 < len(event) < 300_000 and len(json.dumps(said)) > 60_000
    at = str(int(time.time()))
    signed = hmac.new(WEBHOOKS.encode(), f"{at}.".encode() + event, hashlib.sha256).hexdigest()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=application), base_url="http://api"
    ) as http:
        for body in (event, in_pieces(event)):
            answer = await http.post("/stripe/webhook", content=body, headers={
                "stripe-signature": f"t={at},v1={signed}"})
            assert answer.status_code == 200, answer.text
        # Read whole, and nothing in it is refused: only the video does not exist.
        answer = await http.patch(f"/jobs/{uuid4()}/dossier", json=said, headers=token(account[0]))
        assert answer.status_code == 404, answer.text


async def test_a_whole_visit_asks_every_route_and_none_fails(
    application, db_pool, account, tmp_path
):
    asked = set()

    async def door(scope, receive, send):
        await application(scope, receive, send)
        asked.add((scope["method"], scope["route"].path))

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(door, raise_app_exceptions=False), base_url="http://api"
    ) as http:

        async def ask(user, method, path, status=200, **said):
            answer = await http.request(method, path, headers=token(user) if user else {}, **said)
            assert answer.status_code == status, f"{method} {path}: {answer.text}"
            return answer.json() if answer.content else None

        # Somebody passes by, then opens an account: nothing is known of them yet.
        assert (await ask(None, "GET", "/health"))["minutes"] is None
        assert (await ask(None, "GET", "/public/stats"))["clips_generated"] == 0
        assert await ask(None, "POST", "/auth/turnstile/verify", json={"token": "x"}) == {
            "ok": True}
        newcomer = uuid4()
        async with db_pool.acquire() as conn:
            await conn.execute(
                "insert into auth.users (id, email) values ($1, 'new@example.com')", newcomer)
        me = await ask(newcomer, "GET", "/me")
        assert me["profile"]["user_id"] == str(newcomer)
        assert me["subscription"] is None
        for path in ("/campaigns", "/jobs"):
            assert await ask(newcomer, "GET", path) == []
        assert (await ask(newcomer, "POST", "/billing/checkout", json={}))[
            "checkout_url"] == "https://pay.test/1"
        assert await ask(newcomer, "POST", "/billing/sync") == {"active": False, "changed": False}
        said = json.dumps({"id": "evt_1", "object": "event", "type": "payout.paid",
                           "api_version": "2025-04-30.basil", "created": int(time.time()),
                           "data": {"object": {"id": "po_1", "object": "payout"}}})
        seal = hmac.new(WEBHOOKS.encode(), f"{(at := int(time.time()))}.{said}".encode(),
                        hashlib.sha256).hexdigest()
        paid = await http.post("/stripe/webhook", content=said,
                               headers={"stripe-signature": f"t={at},v1={seal}"})
        assert (paid.status_code, paid.json()) == (200, {"received": True})

        # A customer who has used everything: a video and its clip, in two versions.
        customer = account[0]
        video, clip = await saved_clip(db_pool, account)
        async with db_pool.acquire() as conn:
            await conn.execute(
                """update profiles set is_admin = true, stripe_customer_id = 'cus_2',
                                       full_name = 'Someone' where user_id = $1""", customer)
            await conn.execute(
                """update subscriptions set current_period_end = now() + interval '9 days'
                    where user_id = $1""", customer)
            await conn.execute(
                """update jobs set source_title = 'A video', source_channel = 'A channel',
                          look = 'brut', current_step = 'done', duration_seconds = 900,
                          credits_charged = 1, transcription_cost_cents = 2, analysis_tokens = 3,
                          vision_frames_count = 4, render_seconds = 5, storage_bytes = 6,
                          total_cost_estimate_cents = 7, dossier = '{"people": []}',
                          started_at = now() - interval '14 minutes', finished_at = now()
                    where id = $1""", video)
            for _ in range(service_state.PACE_MIN_VIDEOS):
                await conn.execute(
                    """insert into jobs (user_id, campaign_id, source_url, target_clip_count,
                                         credits_estimated, credits_charged, status, started_at,
                                         finished_at)
                       values ($1, $2, 'https://youtu.be/abcdefghijk', 1, 1, 1, 'completed',
                               now() - interval '14 minutes', now())""", *account)
        for n in (1, 2):
            film = tmp_path / f"clips/0-{n}.mp4"
            film.parent.mkdir(exist_ok=True)
            film.write_bytes(b"film")
            film.with_suffix(".jpg").write_bytes(b"still")

        service_state.forget()
        assert (await ask(None, "GET", "/health"))["minutes"] == 15
        me = await ask(customer, "GET", "/me")
        assert me["subscription"]["plan_code"] == "starter"
        assert (await ask(customer, "GET", "/credits")) == me["credits"] == {"balance": 10}
        assert await ask(customer, "PUT", "/me/theme", json={
            "theme": "encre", "source": "menu"}) == {"saved": True}
        assert await ask(customer, "PUT", "/me/trade", json={"trade": "agency"}) == {
            "trade": "agency"}
        await ask(customer, "PUT", "/me/here", 204, json={"language": "fr"})
        assert await ask(customer, "PUT", "/me/letters", json={"wanted": False}) == {
            "wanted": False}
        campaign = await ask(customer, "POST", "/campaigns", 201, json={"name": "Second"})
        assert campaign["id"] in [c["id"] for c in await ask(customer, "GET", "/campaigns")]
        assert (await ask(customer, "POST", "/billing/portal"))[
            "portal_url"] == "https://portal.test/1"

        page = await ask(customer, "GET", f"/jobs/{video}")
        assert {name for name, value in page["job"].items() if value is None} == {
            "series_id", "series_position", "error_code", "error_message", "failed_step"}
        assert (page["clips"][0]["id"], len(page["clips"][0]["versions"])) == (clip, 2)
        assert page["job"] in await ask(customer, "GET", "/jobs")
        assert await ask(customer, "PATCH", f"/jobs/{video}/dossier", json={
            "audience": "everybody"}) == {
                "people": None, "stars": None, "audience": "everybody", "words": None,
                "avoid": None}

        posters = await ask(customer, "GET", "/clips/posters", params={"ids": [clip]})
        still = posters["posters"][0]
        film = await ask(customer, "GET", f"/clips/{clip}/preview", params={"version": 2})
        kept = await ask(customer, "GET", f"/clips/{clip}/download")
        for url, holds in (
            (still["poster_url"], b"still"), (still["other_url"], b"still"),
            (film["url"], b"film"), (film["poster_url"], b"still"), (kept["url"], b"film"),
        ):
            assert (await http.get(url.removeprefix("http://localhost:8000"))).content == holds
        assert (await ask(customer, "POST", f"/clips/{clip}/version", json={
            "version": 2}))["chosen_version"] == 2
        await keep_words(db_pool, clip, ["Velo", "livre"])
        assert await ask(customer, "POST", "/clips/words", json={"edits": [{
            "clip_id": clip, "version": 1, "word": 0, "was": "Velo", "becomes": "Vélomiro"}]}) == {
                "films": 1}
        assert (await ask(customer, "POST", f"/clips/{clip}/feedback", 201, json={
            "kind": "good"}))["clip_id"] == clip
        assert await ask(customer, "POST", "/events", json={"event": "clip_play"}) == {"ok": True}
        assert await ask(customer, "POST", "/reports", 201, json={
            "message": "The sound is late", "page": f"/app/jobs/{video}", "clip_id": clip,
            "seen": {"width": 390, "height": 844, "locale": "fr"}}) == {"received": True}

        sent = await ask(customer, "POST", "/jobs", 201, json={
            "source_url": "https://youtu.be/bcdefghijkl", "look": "surligne"})
        page = await ask(customer, "GET", f"/jobs/{sent['id']}")
        assert page == {"job": sent, "clips": [], "waiting": {"ahead": 0, "service": "ready"}}
        assert (await ask(customer, "POST", f"/jobs/{sent['id']}/cancel"))["status"] == "canceled"
        # It wins a client: a clip of their video, a message, what became of it.
        nolwa = await ask(customer, "POST", "/prospects", 201, json={
            "profile": "instagram.com/nolwa_live", "video": "https://youtu.be/efghijklmno"})
        there = f"/prospects/{nolwa['id']}"
        await ask(customer, "PUT", "/prospects/sender", 204, json={"name": "Sohan"})
        letter = await ask(customer, "POST", f"{there}/letters", 202, json={"network": "x"})
        await db_pool.execute(
            """update prospect_letters set status = 'ready', letters = '[{"text": "a"}]'""")
        await ask(customer, "PATCH", f"/prospects/letters/{letter['id']}", 204, json={
            "at": 0, "text": "Salut Nolwa"})
        assert (await ask(customer, "POST", f"{there}/sent", json={
            "network": "x", "today": "2026-12-29", "letter_id": letter["id"]}))["sent_count"] == 1
        back = await ask(customer, "DELETE", f"{there}/sent/{letter['id']}")
        assert back["state"] == "open"
        assert (await ask(customer, "PUT", f"{there}/video", json={
            "video": "https://youtu.be/efghijklmno"}))["job_id"] == nolwa["job_id"]
        assert (await ask(customer, "PATCH", there, json={"state": "yes"}))["state"] == "yes"
        await ask(customer, "DELETE", there, 204)
        await ask(customer, "POST", f"/jobs/{nolwa['job_id']}/cancel")

        series = await ask(customer, "POST", "/series", 201, json={"source_urls": [
            "https://youtu.be/cdefghijklm", "https://youtu.be/defghijklmn"]})
        assert await ask(customer, "GET", f"/series/{series['id']}") == series

        # The same account runs the service.
        assert (await ask(customer, "GET", "/admin/space"))["money"]["clips"] == 1
        report = await db_pool.fetchval("select min(id) from problem_reports")
        await ask(customer, "PATCH", f"/admin/reports/{report}", 204, json={"status": "fixed"})
        await ask(customer, "PUT", f"/admin/videos/{video}/settled", 204, json={"settled": True})

    routes = {(method, route.path) for route in application.routes
              if isinstance(route, APIRoute) for method in route.methods}
    assert asked == routes
