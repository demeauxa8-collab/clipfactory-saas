"""What customers use is counted, and what is written of it stays small."""

import asyncio
import json
import logging
import re
from pathlib import Path
from types import SimpleNamespace
from typing import get_args
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
import structlog
from app.log_sanitize import short_address
from app.rate_limit import limiter
from app.schemas import CampaignCreate, SiteEvent
from app.services import analytics, campaigns
from test_every_route import application, token  # noqa: F401 (application is a fixture)

pytestmark = pytest.mark.asyncio

HOUR, DAY = 3600, 86_400


@pytest_asyncio.fixture
async def visit(application, account, monkeypatch):  # noqa: F811
    """Requests to the whole application, signed in or not, then all that they had written."""
    from app import main  # reads the settings as soon as it is imported

    clock = SimpleNamespace(now=10.0 * DAY)
    monkeypatch.setattr(analytics, "monotonic", lambda: clock.now)
    monkeypatch.setattr(analytics, "_lines", analytics.Seen(seconds=DAY))
    monkeypatch.setattr(main, "_uses", analytics.Seen(seconds=HOUR))
    monkeypatch.setattr(limiter, "enabled", False)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=application), base_url="http://api"
    ) as http:

        async def visit(*asked, who=account[0], after=0):
            clock.now += after
            headers = token(who) if who else {}
            answers = []
            for method, path, *body in asked:
                answer = await http.request(method, path, headers=headers, json=(body or [None])[0])
                answers.append(answer.status_code)
            while analytics._background:
                await asyncio.gather(*analytics._background)
            return answers

        yield visit


async def written(pool, name="api_request"):
    rows = await pool.fetch(
        """select user_id, path, properties, octet_length(e::text) as size
             from analytics_events e where event_name = $1 order by created_at""", name)
    return [{**row, **json.loads(row["properties"])} for row in rows]


async def test_nothing_is_written_of_somebody_who_is_not_signed_in(db_pool, visit):
    nowhere = "/" + "a" * 5000
    asked = [("GET", "/me"), ("GET", nowhere), ("POST", "/jobs"), ("GET", "/public/stats")]
    assert await visit(*asked, who=None) == [401, 404, 401, 200]
    assert await written(db_pool) == []


async def test_a_use_is_written_once_an_hour_by_the_name_of_its_route(db_pool, account, visit):
    video = ("GET", f"/jobs/{uuid4()}")
    assert await visit(*[("GET", "/me")] * 3, video, video) == [200] * 3 + [404] * 2
    assert [(row["route"], row["method"], row["status"], row["user_id"], row["path"])
            for row in await written(db_pool)] == [
        ("/me", "GET", 200, account[0], None), ("/jobs/{job_id}", "GET", 404, account[0], None)]
    await visit(("GET", "/me"), after=HOUR - 1)
    assert len(await written(db_pool)) == 2
    await visit(("GET", "/me"), ("GET", "/me"), after=1)
    assert len(await written(db_pool)) == 3


async def test_another_customer_or_another_route_is_another_use(db_pool, visit):
    other = uuid4()
    await db_pool.execute("insert into auth.users (id, email) values ($1, 'b@example.com')", other)
    await visit(("GET", "/me"))
    await visit(("GET", "/me"), ("GET", "/credits"), who=other)
    assert sorted((row["route"], row["user_id"] == other) for row in await written(db_pool)) == [
        ("/credits", True), ("/me", False), ("/me", True)]


async def test_a_long_address_leaves_a_short_line(db_pool, visit):
    """The address belongs to whoever asks: it is never written."""
    assert await visit(("GET", "/jobs/" + "a" * 5000), ("GET", "/" + "b" * 5000)) == [422, 404]
    assert [(line["route"], line["size"] < 400) for line in await written(db_pool)] == [
        ("/jobs/{job_id}", True)]


async def test_an_account_writes_so_much_in_a_day_and_its_requests_still_work(
    db_pool, visit, monkeypatch
):
    monkeypatch.setattr(analytics, "MOST_A_DAY", 5)
    other, told = uuid4(), ("POST", "/events", {"event": "pageview"})
    await db_pool.execute("insert into auth.users (id, email) values ($1, 'b@example.com')", other)
    assert await visit(*[told] * 8) == [200] * 8
    assert len(await written(db_pool, "pageview")) == 5
    assert await visit(("GET", "/me"), told) == [200, 200]
    assert await written(db_pool) == [], "the same limit for every kind of line"
    await visit(told, who=other)
    assert len(await written(db_pool, "pageview")) == 6, "each account has its own"
    await visit(told, after=DAY)
    assert len(await written(db_pool, "pageview")) == 7, "and starts again the next day"


@pytest.mark.parametrize(("said", "status"), [
    ({"message": "\U0001f600" * 300, "source": "a" * 200, "kind": "error"}, 200),
    ({"a": "b" * 1491}, 200),
    ({"a": "b" * 1492}, 422),
    ({str(n): n for n in range(1000)}, 422),
])
async def test_what_the_site_tells_is_short(db_pool, visit, said, status):
    assert await visit(("POST", "/events", {"event": "pageview", "properties": said})) == [status]
    kept = [json.loads(row["properties"]) for row in await written(db_pool, "pageview")]
    assert kept == ([said] if status == 200 else [])


async def test_a_browser_tells_only_what_the_site_has_it_tell(db_pool, visit):
    """An event of ours, a letter sent or a clip taken, is never written from outside."""
    for name in ("letter_sent", "clip_download", "failed_video_settled", "anything"):
        assert await visit(("POST", "/events", {"event": name})) == [422]
    web = Path(__file__).parents[3] / "apps/web"
    told = {
        name
        for folder in ("app", "components", "lib")
        for file in web.glob(f"{folder}/**/*.ts*")
        for name in re.findall(r'\btrack\(\s*"(\w+)"', file.read_text())
    }
    assert told == set(get_args(SiteEvent))


async def test_a_long_address_is_cut_and_the_visit_still_counts(db_pool, visit):
    said = {"event": "pageview", "path": "/" + "a" * 5000, "referrer": "https://a.test/?" + "b" * 5000}
    assert await visit(("POST", "/events", said)) == [200]
    [row] = await db_pool.fetch("select path, referrer from analytics_events where source = 'web'")
    assert (len(row["path"]), len(row["referrer"])) == (300, 300)


async def test_an_account_has_so_many_campaigns_and_reads_its_own_first(
    db_pool, account, visit, monkeypatch
):
    limits = SimpleNamespace(campaigns_per_account=3)  # the account of the test has one
    monkeypatch.setattr(campaigns, "get_settings", lambda: limits)
    opened = [("POST", "/campaigns", {"name": name}) for name in "abc"]
    assert await visit(*opened) == [201, 201, 409]
    other = uuid4()
    await db_pool.execute("insert into auth.users (id, email) values ($1, 'b@example.com')", other)
    assert await visit(opened[0], who=other) == [201], "each account has its own"
    for name in "vwxyz":
        await db_pool.execute(
            "insert into campaigns (user_id, name, origin) values ($1, $2, 'video')",
            account[0], name,
        )
    async with db_pool.acquire() as conn:
        read = await campaigns.list_campaigns(conn, str(account[0]))
    assert {one.origin for one in read} == {"owner"} and len(read) == 3


async def test_two_campaigns_sent_together_do_not_share_the_last_place(
    db_pool, account, monkeypatch
):
    monkeypatch.setattr(campaigns, "get_settings", lambda: SimpleNamespace(campaigns_per_account=2))

    async def opened(name):
        async with db_pool.acquire() as conn:
            return await campaigns.create_campaign(
                conn, user_id=str(account[0]), payload=CampaignCreate(name=name)
            )

    made = await asyncio.gather(*(opened(name) for name in "abcd"), return_exceptions=True)
    assert sum(isinstance(one, campaigns.TooManyCampaigns) for one in made) == 3


async def test_a_campaign_takes_all_that_its_form_takes_and_no_more(db_pool, visit):
    """400 letters between commas, 2,000 on as many lines as there are."""
    fields = CampaignCreate.model_fields
    longest = {name: "é" * fields[name].metadata[-1].max_length
               for name in ("name", "audience", "niche", "tone", "goal")}
    form = {**longest, "avoid_topics": ["é"] * 200, "example_hooks": ["é"] * 1000}
    assert await visit(("POST", "/campaigns", form)) == [201]
    for name in ("avoid_topics", "example_hooks"):
        for free in (["a" * 2001], ["a"] * 1001, [""] * 2002):
            assert await visit(("POST", "/campaigns", {"name": "a", name: free})) == [422]
    kept = await db_pool.fetch("select example_hooks from campaigns where name = $1", "é" * 80)
    assert [len(row["example_hooks"]) for row in kept] == [1000]
    assert await db_pool.fetchval("select count(*) from campaigns where name = 'a'") == 0


async def test_every_write_has_its_brake(application):  # noqa: F811
    braked = limiter._route_limits  # by the name of the function
    free = [route.path for route in application.routes
            if getattr(route, "methods", set()) & {"POST", "PUT", "PATCH", "DELETE"}
            and f"{route.endpoint.__module__}.{route.endpoint.__name__}" not in braked]
    assert free == []


async def test_the_journal_of_the_server_is_filtered(application, monkeypatch):  # noqa: F811
    from app import main

    journal, before = logging.getLogger("uvicorn.access"), structlog.get_config()
    monkeypatch.setattr(journal, "filters", [])
    main._configure_logging("info")
    structlog.configure(**before)
    assert journal.filters == [short_address]
