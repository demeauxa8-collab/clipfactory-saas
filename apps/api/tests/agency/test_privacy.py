"""A review or invitation link is a password: its token must stay out of logs and analytics."""

from uuid import uuid4

import httpx
import pytest

pytestmark = pytest.mark.asyncio

TOKEN = "capability-token-value"


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", f"/public/review/{TOKEN}"),
        ("GET", f"/public/review/{TOKEN}?limit=0"),
        ("HEAD", f"/public/review/{TOKEN}"),
        ("POST", f"/public/review/{TOKEN}"),
        ("GET", f"/public/review/{TOKEN}/"),
        ("GET", f"//public/review/{TOKEN}"),
        ("GET", f"/public/review/{TOKEN}/unknown"),
        ("GET", f"/public/review/{TOKEN}/clips/{uuid4()}"),
        ("POST", f"/public/review/{TOKEN}/clips/not-an-id"),
        ("POST", f"/invites/{TOKEN}/accept"),
        ("GET", f"/invites/{TOKEN}/accept"),
        ("GET", f"/invites/{TOKEN}"),
    ],
)
async def test_tokens_never_reach_analytics_or_the_access_log(api, monkeypatch, method, path):
    from app import main

    recorded, logged = [], []
    monkeypatch.setattr(
        main, "_record_api_request", lambda request, _: recorded.append(request.url.path)
    )
    app = api._transport.app

    async def server(scope, receive, send):
        async def respond(message):
            # uvicorn writes its access log line here, from the same scope.
            if message["type"] == "http.response.start":
                logged.append(scope["path"] + scope["raw_path"].decode())
            await send(message)

        await app(scope, receive, respond)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=server), base_url="http://testserver"
    ) as client:
        await client.request(method, httpx.URL("http://testserver" + path))
    assert len(recorded) == len(logged) == 1
    assert TOKEN not in recorded[0] + logged[0]
    assert "{token}" in recorded[0] and "{token}" in logged[0]


async def test_other_paths_are_recorded_as_they_are(api, monkeypatch, accounts):
    from app import main

    recorded = []
    monkeypatch.setattr(
        main, "_record_api_request", lambda request, _: recorded.append(request.url.path)
    )
    await api.get(f"/orgs/{accounts['org_id']}")
    assert recorded == [f"/orgs/{accounts['org_id']}"]
