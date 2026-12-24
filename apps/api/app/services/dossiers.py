"""What was found about a video, once its owner has put it right.

The worker writes `jobs.dossier` once. What the owner changes goes beside it, field by field: the
page of the video shows theirs over what was found, and so does the next search of the worker.
"""

from __future__ import annotations

import asyncpg

from ..schemas import DossierChanges


async def correct(
    conn: asyncpg.Connection, *, user_id: str, job_id: str, changes: DossierChanges
) -> DossierChanges | None:
    """Everything the owner has put right so far. None when they have no such video, or when
    nothing was found about it yet."""
    kept = await conn.fetchval(
        """
        update jobs
           set dossier_by_owner = coalesce(dossier_by_owner, '{}'::jsonb) || $3::jsonb
         where id = $1 and user_id = $2 and dossier is not null
        returning dossier_by_owner
        """,
        job_id,
        user_id,
        changes.model_dump_json(exclude_none=True),
    )
    return DossierChanges.model_validate_json(kept) if kept is not None else None
