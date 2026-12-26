"""The delivered clips as their owner sees them: never where a file is, links are given one by one
by routers/clips.py."""

from __future__ import annotations

import json
from typing import Any

import asyncpg

from ..schemas import ClipOut, ClipSegment, ClipVersion

_SHOWN = """id, job_id, idx, title, hook_text, rationale, visual_summary, transcript_excerpt,
            start_seconds, end_seconds, duration_seconds, rendered_duration_seconds, segments,
            score_total, score_breakdown, width, height, versions, chosen_version"""

# The row of a clip describes the version in use: choosing one copies it over the row, and whoever
# lists, plays or downloads the clip has nothing else to look at (clip_versions.sql). Keeping a
# version is also the owner's verdict on the clip: "good", whatever they had said before.
_CHOOSE_SQL = f"""
    with wanted as (
      select id, versions -> ($3::int - 1) as version
        from clips where id = $1 and user_id = $2
         for update
    ), chosen as (
      update clips c
         set hook_text = v.hook_text, rationale = v.rationale,
             transcript_excerpt = v.transcript_excerpt,
             start_seconds = v.start_seconds, end_seconds = v.end_seconds, segments = v.segments,
             rendered_duration_seconds = v.rendered_duration_seconds,
             r2_key = v.r2_key, preview_r2_key = v.preview_r2_key, bytes = v.bytes,
             chosen_version = $3, version_chosen_at = now()
        from wanted, jsonb_populate_record(null::clips, wanted.version) v
       where c.id = wanted.id and wanted.version is not null
      returning c.*
    ), liked as (
      insert into campaign_feedback (clip_id, user_id, campaign_id, kind)
      select chosen.id, chosen.user_id, jobs.campaign_id, 'good'
        from chosen join jobs on jobs.id = chosen.job_id
      on conflict (clip_id, user_id)
        do update set kind = excluded.kind, note = null, created_at = now()
    )
    select {_SHOWN} from chosen
"""


async def of_job(conn: asyncpg.Connection, *, user_id: str, job_id: str) -> list[ClipOut]:
    rows = await conn.fetch(
        f"select {_SHOWN} from clips where job_id = $1 and user_id = $2 order by idx",
        job_id,
        user_id,
    )
    return [_shown(row) for row in rows]


async def choose_version(
    conn: asyncpg.Connection, *, user_id: str, clip_id: str, version: int
) -> ClipOut | None:
    """The clip in the version its owner prefers; None when they have no such clip or version."""
    row = await conn.fetchrow(_CHOOSE_SQL, clip_id, user_id, version)
    return _shown(row) if row else None


def _shown(row: asyncpg.Record) -> ClipOut:
    return ClipOut.model_validate(
        {
            **row,
            "id": str(row["id"]),
            "job_id": str(row["job_id"]),
            "segments": _segments(json.loads(row["segments"] or "[]")),
            "score_breakdown": _scores(json.loads(row["score_breakdown"] or "null")),
            "versions": [
                ClipVersion.model_validate(
                    {**version, "number": number, "segments": _segments(version["segments"])}
                )
                for number, version in enumerate(json.loads(row["versions"]), 1)
            ],
        }
    )


def _segments(value: Any) -> list[ClipSegment]:
    """Clips made before today's roles hold others: a passage that cannot be read is left out."""
    segments = []
    for raw in value if isinstance(value, list) else []:
        try:
            segments.append(ClipSegment.model_validate(raw))
        except ValueError:
            continue
    return segments


def _scores(value: Any) -> dict[str, int] | None:
    if not isinstance(value, dict):
        return None
    scores = {}
    for name, score in value.items():
        try:
            scores[name] = int(score)
        except (TypeError, ValueError):
            continue
    return scores
