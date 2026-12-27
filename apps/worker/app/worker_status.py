"""What this worker can do right now, and whether it may start another video.

The API's health check and the customer's waiting page read one short-lived Redis
key. It is refreshed while the loop turns or a video runs, so a stopped, stuck or
cut-off worker lets it expire: silence is the signal.

A video is only started when the model provider accepts our account and the disk has room
for it. After an outage (the provider, our connection, a platform that turns our machine
away) the next one waits a little longer each time: one customer's video tests the way,
the others stay queued instead of failing one after the other. A provider that went away is
asked first, with a question of a few words (provider_probe.py): no video leaves before it
answers. Links nobody can fetch are an outage when they come from two accounts: those of a single
one may all be bad, and the others wait a minute for each try, never ten.

Beside other workers (side_by_side.py) an outage is still one: the worker that met it says so
in Redis, and the others wait with it.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass

import httpx
import structlog

from .disk_room import DiskRoom
from .provider_probe import provider_answers
from .settings import get_settings

log = structlog.get_logger()

STATUS_KEY = "clipfactory:worker:status"
# The outage one of several workers waits for the end of. It outlives the pause by its TTL: the
# time for the worker that met it to try the way with a video, before the others follow.
OUTAGE_KEY = "clipfactory:worker:outage"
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
# Of these, the ones a question to the provider can say are over.
PROBED = OUTAGES - {"source_blocked"}
PROBE_EVERY_SECONDS = 60.0

# Whether all we failed to fetch, since a video was last delivered, comes from one account.
ONE_ACCOUNT_SQL = """
    select count(distinct user_id) = 1 from jobs
     where (status = 'queued' and retry_count > 0)
        or (status = 'failed' and error_code = 'source_blocked' and finished_at > greatest(
              now() - interval '1 hour',
              (select max(finished_at) from jobs where status = 'completed')))
"""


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


class WorkerStatus:
    def __init__(self, client, pool, *, slot: int = 0) -> None:
        self._client = client
        self._pool = pool
        self._slot = slot  # 0: no other worker
        self._elsewhere = False  # another one waits for the end of an outage, and speaks for all
        self._disk = DiskRoom(pool)
        self._account = Account()
        self._disk_low = False
        self._next_check = 0.0
        self._outages = 0
        self._resume_at = 0.0
        self._ask_first = False  # the provider went away: no video before it answers
        self._away = False  # and a video waits for it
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
        return self._held or self._away

    @property
    def _held(self) -> bool:
        return (
            self._account.refused
            or self._disk_low
            or self._elsewhere
            or time.monotonic() < self._resume_at
        )

    async def turn(self) -> bool:
        """One healthy turn of the loop. True when a video may start."""
        if time.monotonic() >= self._next_check:
            await self._check_account()
        if (low := await self._disk.is_low()) != self._disk_low:
            self._disk_low = low
            log.error("worker.disk", low=low)
        await self._wait_together()
        if self._ask_first and not self._held:
            await self._ask_the_provider()
        self._turned_at = time.monotonic()
        if self._current() != self._announced:
            await self._publish()
        # With an empty queue nobody was asked yet: a video arriving now waits for the next turn.
        return not (self.paused or self._ask_first)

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
        if error_code == "source_blocked" and await self._from_one_account():
            pause = PAUSES_AFTER_OUTAGE_SECONDS[0]
        else:
            pause = PAUSES_AFTER_OUTAGE_SECONDS[
                min(self._outages, len(PAUSES_AFTER_OUTAGE_SECONDS) - 1)
            ]
            self._outages += 1
        self._resume_at = time.monotonic() + pause
        self._ask_first = self._away = error_code in PROBED
        self._next_check = 0.0
        log.error("worker.paused", reason=error_code, seconds=pause)
        await self._wait_together()
        await self._publish()

    async def _from_one_account(self) -> bool:
        try:
            return await self._pool.fetchval(ONE_ACCOUNT_SQL)
        except Exception as exc:
            log.warning("worker.queue_check.error", error_type=type(exc).__name__)
            return False

    async def _wait_together(self) -> None:
        """The first worker that meets an outage says so until it is over. The others follow it,
        and count it: the pauses get longer whoever tries."""
        if not self._slot:
            return
        try:
            raw = await self._client.get(OUTAGE_KEY)
            said = json.loads(raw) if raw else {"slot": self._slot}
            self._elsewhere = said["slot"] != self._slot
            if self._elsewhere:
                self._outages = max(self._outages, said["outages"])
            elif self._away or time.monotonic() < self._resume_at:
                mine = {"slot": self._slot, "outages": self._outages}
                await self._client.set(OUTAGE_KEY, json.dumps(mine), ex=STATUS_TTL_SECONDS)
        except Exception as exc:
            self._elsewhere = False  # each one still knows what it met itself
            log.warning("worker.outage_unshared", error_type=type(exc).__name__)

    async def _ask_the_provider(self) -> None:
        """Only for a video that waits: an empty queue costs nothing, and is not a paused one."""
        try:
            waiting = await self._pool.fetchval(
                "select exists (select 1 from jobs where status = 'queued')"
            )
        except Exception as exc:
            log.warning("worker.queue_check.error", error_type=type(exc).__name__)
            return  # the loop is about to meet the same database, and waits for it
        self._away = waiting and not await provider_answers()
        if self._away:
            self._resume_at = time.monotonic() + PROBE_EVERY_SECONDS
        elif waiting:
            self._ask_first = False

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
        if self._elsewhere:
            return  # the one that met the outage knows when it ends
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
                await self._wait_together()
                await self._publish()
