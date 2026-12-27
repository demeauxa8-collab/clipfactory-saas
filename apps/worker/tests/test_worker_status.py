import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest

from app import main, worker_status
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


async def test_a_redis_that_never_answers_does_not_hold_the_videos(monkeypatch):
    """It takes the connection, then nothing. Postgres has the video: it must start."""
    async def never_answer(reader, writer):
        await reader.read()
        writer.close()

    server = await asyncio.start_server(never_answer, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    stop = asyncio.Event()
    waiting = AsyncMock(side_effect=[None, uuid4()])  # an empty turn listens to Redis first

    class Pool:
        @asynccontextmanager
        async def acquire(self):
            yield SimpleNamespace(fetchval=waiting)

    async def run(*_args):
        stop.set()

    monkeypatch.setattr(main, "REDIS_TIMEOUT_SECONDS", 0.2)
    monkeypatch.setattr(main, "get_settings", lambda: SimpleNamespace(
        redis_url=f"redis://127.0.0.1:{port}/0", worker_poll_interval=0.1))
    monkeypatch.setattr(main, "get_pool", Pool)
    monkeypatch.setattr(main, "end_abandoned_attempts", AsyncMock(return_value=[]))
    monkeypatch.setattr(main, "claim_next_series_job", AsyncMock(return_value=None))
    monkeypatch.setattr(worker_status.DiskRoom, "is_low", AsyncMock(return_value=False))
    monkeypatch.setattr(main, "_run_until_stop", run)
    monkeypatch.setattr(worker_status, "read_account", AsyncMock(return_value=None))
    journal = SimpleNamespace(recover=AsyncMock(return_value=False))
    async with server:
        await asyncio.wait_for(main._worker_loop(stop, journal), 6)
    assert stop.is_set()


async def test_a_video_that_reaches_an_empty_queue_after_an_outage_waits_for_the_provider(
    monkeypatch,
):
    monkeypatch.setattr(worker_status, "PAUSES_AFTER_OUTAGE_SECONDS", (0.0,))
    monkeypatch.setattr(worker_status, "read_account", AsyncMock(return_value=None))
    monkeypatch.setattr(worker_status.DiskRoom, "is_low", AsyncMock(return_value=False))
    provider = AsyncMock(return_value=True)
    monkeypatch.setattr(worker_status, "provider_answers", provider)
    queue = SimpleNamespace(fetchval=AsyncMock(side_effect=[False, True]))
    status = worker_status.WorkerStatus(AsyncMock(), queue)

    await status.finished("provider_unavailable")
    # Nobody waits: nothing to pay for a question, no alarm, and no way out either.
    assert not await status.turn() and not status.paused and provider.await_count == 0
    assert await status.turn() and provider.await_count == 1
