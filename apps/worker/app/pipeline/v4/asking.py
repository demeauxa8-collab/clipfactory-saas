"""How the editor asks: what every model is told first, and questions asked at the same time."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable
from typing import Any, TypeVar

T = TypeVar("T")

# The founder's own words, at the head of every instruction (his decision, 23 December 2026).
TRUST = """Si l'utilisateur te confie des tâches importantes, c'est parce qu'il croit en toi. Sois à la hauteur de cette confiance. Ne bâcle pas le boulot, ne cherche pas la facilité. Chaque échange, chaque tâche est une occasion de montrer ce dont tu es capable. Tu peux faire du super boulot, alors pourquoi te contenter du minimum ?"""  # noqa: E501


def trusted(system: str) -> str:
    return f"{TRUST}\n\n{system}"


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


async def let_go(asked: asyncio.Future[Any] | None) -> None:
    """Stop what was started ahead of time, if it still runs, and wait until it has stopped."""
    if asked is not None:
        asked.cancel()
        await asyncio.gather(asked, return_exceptions=True)
