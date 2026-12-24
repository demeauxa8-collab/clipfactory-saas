"""What this worker can do right now, and whether it may start another video.

The API's health check and the customer's waiting page read one short-lived Redis
key. It is refreshed while the loop turns or a video runs, so a stopped, stuck or
cut-off worker lets it expire: silence is the signal.

A video is only started when the model provider accepts our account and the disk has room
for it. After an outage (the provider, our connection, a platform that turns our machine
away) the next one waits a little longer each time: one customer's video tests the way,
the others stay queued instead of failing one after the other.
"""

from __future__ import annotations

import asyncio
import json
import shutil
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass

import httpx
import structlog

from .settings import get_settings

log = structlog.get_logger()

STATUS_KEY = "clipfactory:worker:status"
STATUS_TTL_SECONDS = 90
BEAT_SECONDS = 15.0
# An idle turn lasts as long as one queue poll, a couple of seconds.
STUCK_AFTER_SECONDS = 60.0
PAUSED_TURN_SECONDS = 1.0

# The key lookup is free; a refused account is looked up more often to restart
# within seconds of being topped up.
ACCOUNT_CHECK_SECONDS = 300.0
REFUSED_CHECK_SECONDS = 20.0
LOW_CREDIT_DOLLARS = 2.0
PAUSES_AFTER_OUTAGE_SECONDS = (60.0, 180.0, 600.0)
OUTAGES = frozenset({"provider_unavailable", "network_unavailable", "source_blocked"})


@dataclass(frozen=True)
class Account:
    refused: bool = False
    low: bool = False


async def read_account() -> Account | None:
    """Our key at the model provider; None when the lookup itself says nothing.

    Only the key's own spending cap is visible here. An empty account behind an
    uncapped key shows up as a refused video, which starts a pause.
    """
    settings = get_settings()
    if not settings.openrouter_api_key or settings.has_full_fallback:
        return None
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(
                settings.openrouter_base_url.rstrip("/") + "/key",
                headers={"Authorization": f"Bearer {settings.openrouter_api_key}"},
            )
        if response.status_code == 401:
            return Account(refused=True, low=True)
        response.raise_for_status()
        remaining = response.json()["data"].get("limit_remaining")
        if remaining is None:
            return Account()
        return Account(refused=float(remaining) <= 0, low=float(remaining) < LOW_CREDIT_DOLLARS)
    except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError) as exc:
        log.warning("worker.account_check.error", error_type=type(exc).__name__)
        return None


def disk_is_low() -> bool:
    """Too little room for a long video: its source, its renders, its clips."""
    settings = get_settings()
    try:
        free = shutil.disk_usage(settings.worker_tmp_dir).free
    except OSError as exc:
        log.warning("worker.disk_check.error", error_type=type(exc).__name__)
        return False
    return free < settings.min_free_disk_gb * 1e9


class WorkerStatus:
    def __init__(self, client) -> None:
        self._client = client
        self._account = Account()
        self._disk_low = False
        self._next_check = 0.0
        self._outages = 0
        self._resume_at = 0.0
        self._turned_at: float | None = None
        self._announced: dict[str, str] | None = None
        self._working = False
        self._beating: asyncio.Task | None = None

    async def start(self) -> None:
        self._beating = asyncio.create_task(self._beat())

    async def stop(self) -> None:
        if self._beating is not None:
            self._beating.cancel()
            with suppress(asyncio.CancelledError):
                await self._beating

    @property
    def paused(self) -> bool:
        return (
            self._account.refused or self._disk_low or time.monotonic() < self._resume_at
        )

    async def turn(self) -> bool:
        """One healthy turn of the loop. True when a video may start."""
        if time.monotonic() >= self._next_check:
            await self._check_account()
        if (low := disk_is_low()) != self._disk_low:
            self._disk_low = low
            log.error("worker.disk", low=low)
        self._turned_at = time.monotonic()
        if self._current() != self._announced:
            await self._publish()
        return not self.paused

    @contextmanager
    def working(self) -> Iterator[None]:
        self._working = True
        try:
            yield
        finally:
            self._working = False
            self._turned_at = time.monotonic()

    async def finished(self, error_code: str | None) -> None:
        """Learn from the video that just ended (its error code, None when delivered)."""
        if error_code is None:
            self._outages = 0
        if error_code not in OUTAGES:
            return
        pause = PAUSES_AFTER_OUTAGE_SECONDS[
            min(self._outages, len(PAUSES_AFTER_OUTAGE_SECONDS) - 1)
        ]
        self._outages += 1
        self._resume_at = time.monotonic() + pause
        self._next_check = 0.0
        log.error("worker.paused", reason=error_code, seconds=pause)
        await self._publish()

    async def _check_account(self) -> None:
        before = self._account
        self._account = await read_account() or Account()
        self._next_check = time.monotonic() + (
            REFUSED_CHECK_SECONDS if self._account.refused else ACCOUNT_CHECK_SECONDS
        )
        if self._account != before:
            log.warning(
                "worker.account", refused=self._account.refused, low=self._account.low
            )

    def _current(self) -> dict[str, str]:
        return {
            "state": "paused" if self.paused else "ready",
            "credit": "low" if self._account.low else "ok",
        }

    async def _publish(self) -> None:
        value = self._current()
        try:
            await self._client.set(STATUS_KEY, json.dumps(value), ex=STATUS_TTL_SECONDS)
            self._announced = value
        except Exception as exc:
            # Never at the expense of a video: the key expires and the API says so.
            log.warning("worker.status.error", error_type=type(exc).__name__)

    async def _beat(self) -> None:
        while True:
            await asyncio.sleep(BEAT_SECONDS)
            if self._working or (
                self._turned_at is not None
                and time.monotonic() - self._turned_at < STUCK_AFTER_SECONDS
            ):
                await self._publish()
