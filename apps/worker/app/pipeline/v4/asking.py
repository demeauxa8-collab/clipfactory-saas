"""Questions asked at the same time."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable
from typing import TypeVar

T = TypeVar("T")


async def together(*asked: Awaitable[T]) -> list[T]:
    """Their answers, in order. When one breaks, or when the job is cancelled, the others stop at
    once: an answer nobody will read is still paid for."""
    tasks = [asyncio.ensure_future(one) for one in asked]
    try:
        return list(await asyncio.gather(*tasks))
    finally:
        for task in tasks:
            task.cancel()  # nothing happens to the ones that are done
        await asyncio.gather(*tasks, return_exceptions=True)
