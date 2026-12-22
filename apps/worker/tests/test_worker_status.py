from types import SimpleNamespace

import httpx
import pytest

from app import worker_status
from app.worker_status import Account


def answer(monkeypatch, reply, **settings):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["authorization"]
        if isinstance(reply, Exception):
            raise reply
        return reply

    client = httpx.AsyncClient
    monkeypatch.setattr(
        worker_status.httpx, "AsyncClient",
        lambda **kwargs: client(transport=httpx.MockTransport(handler), **kwargs),
    )
    values = {
        "openrouter_api_key": "test-key", "openrouter_base_url": "https://provider.test/api/v1/",
        "has_full_fallback": False, **settings,
    }
    monkeypatch.setattr(worker_status, "get_settings", lambda: SimpleNamespace(**values))
    return seen


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        (httpx.Response(200, json={"data": {"limit_remaining": None}}), Account()),
        (httpx.Response(200, json={"data": {"limit_remaining": 12.5}}), Account()),
        (httpx.Response(200, json={"data": {"limit_remaining": 1.37}}), Account(low=True)),
        (httpx.Response(200, json={"data": {"limit_remaining": 0}}), Account(True, True)),
        (httpx.Response(200, json={"data": {"limit_remaining": -0.02}}), Account(True, True)),
        (httpx.Response(401, json={"error": {"message": "revoked"}}), Account(True, True)),
        # An outage of the lookup says nothing about our account: videos keep going.
        (httpx.Response(500, text="oops"), None),
        (httpx.Response(200, text="<html>"), None),
        (httpx.Response(200, json=[]), None),
        (httpx.Response(200, json={"data": None}), None),
        (httpx.ConnectError("no route"), None),
        (httpx.ReadTimeout("slow"), None),
    ],
)
async def test_account_is_refused_only_when_the_provider_says_so(monkeypatch, reply, expected):
    seen = answer(monkeypatch, reply)
    assert await worker_status.read_account() == expected
    assert seen == {"url": "https://provider.test/api/v1/key", "auth": "Bearer test-key"}


async def test_no_lookup_when_another_provider_takes_over(monkeypatch):
    seen = answer(monkeypatch, httpx.Response(401), has_full_fallback=True)
    assert await worker_status.read_account() is None
    assert seen == {}
