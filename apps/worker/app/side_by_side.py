"""Several videos at once: a whole worker process for each.

Each one is exactly the worker that makes one video at a time: a video that hangs, crashes or
fills the memory takes nobody else's with it. This parent starts them, starts again the one that
stopped, and hands them the order to stop. launchd and the scripts of ops/macos know one service,
whatever their number.
"""

from __future__ import annotations

import asyncio
import os
import sys
from contextlib import suppress

import structlog

log = structlog.get_logger()

SLOT = "WORKER_SLOT"  # 1, 2...: written by the parent, never in a .env
WORKER = (sys.executable, "-m", "app.main")
START_AGAIN_SECONDS = 10.0  # what launchd waits too (ThrottleInterval)
PARENT_CHECK_SECONDS = 1.0


async def keep_side_by_side(count: int, stop_event: asyncio.Event) -> None:
    await asyncio.gather(*(_keep(slot, stop_event) for slot in range(1, count + 1)))


async def _keep(slot: int, stop_event: asyncio.Event) -> None:
    while not stop_event.is_set():
        worker = await asyncio.create_subprocess_exec(*WORKER, env={**os.environ, SLOT: str(slot)})
        ended = asyncio.create_task(worker.wait())
        stopping = asyncio.create_task(stop_event.wait())
        await asyncio.wait({ended, stopping}, return_when=asyncio.FIRST_COMPLETED)
        stopping.cancel()
        if stop_event.is_set():
            with suppress(ProcessLookupError):
                worker.terminate()
            await ended
            return
        log.error("worker.process_ended", slot=slot, code=ended.result())
        with suppress(TimeoutError):
            await asyncio.wait_for(stop_event.wait(), START_AGAIN_SECONDS)


async def stop_when_alone(stop_event: asyncio.Event) -> None:
    """A parent that was killed hands on nothing, and new workers are about to replace these."""
    parent = os.getppid()
    while parent != 1 and os.getppid() == parent:
        await asyncio.sleep(PARENT_CHECK_SECONDS)
    log.error("worker.parent_ended")
    stop_event.set()
