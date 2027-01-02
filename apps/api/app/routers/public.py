"""Endpoints publics non authentifiés (stats agrégées pour la landing)."""

from __future__ import annotations

import asyncio
import time

from fastapi import APIRouter
from pydantic import BaseModel

from ..db import get_pool

router = APIRouter(prefix="/public", tags=["public"])


# The route is open to everybody, and the numbers move a few times a day.
CACHE_SECONDS = 300.0
_lock = asyncio.Lock()
_known: tuple[float, PublicStats] | None = None


class PublicStats(BaseModel):
    clips_generated: int
    hours_processed: int
    creators_active: int


@router.get("/stats", response_model=PublicStats)
async def public_stats() -> PublicStats:
    global _known
    async with _lock:
        if _known is not None and time.monotonic() - _known[0] < CACHE_SECONDS:
            return _known[1]
        async with get_pool().acquire() as conn:
            row = await conn.fetchrow(
                "select clips_generated, hours_processed, creators_active from public_stats"
            )
        stats = PublicStats(
            clips_generated=int(row["clips_generated"] or 0) if row else 0,
            hours_processed=int(row["hours_processed"] or 0) if row else 0,
            creators_active=int(row["creators_active"] or 0) if row else 0,
        )
        _known = (time.monotonic(), stats)
        return stats
