"""Where a finished clip goes: its files in the storage, then its row in the database.

A row only exists once its files are stored, and only the attempt that owns the video writes it.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from typing import Any

import asyncpg

from ..models import JobContext
from ..storage import delete_file, upload_file
from .job_state import JobStateError
from .poster import upload_poster

Spans = Sequence[tuple[float, float]]  # seconds of the video, from and to
SAME_MOMENTS = 0.5  # of what a clip shows is already in the saved ones: it repeats them


async def saved_spans(pool: asyncpg.Pool, job_id: str) -> list[Spans]:
    """What the clips of an interrupted attempt show: they are kept, and never made twice."""
    rows = await pool.fetch("select segments from clips where job_id = $1 order by idx", job_id)
    return [
        [(float(s["start"]), float(s["end"])) for s in json.loads(row["segments"] or "[]")]
        for row in rows
    ]


def shown_again(spans: Spans, saved: Iterable[Spans]) -> bool:
    total = sum(end - start for start, end in spans)
    shared = sum(
        max(0.0, min(end, until) - max(start, since))
        for start, end in spans
        for clip in saved
        for since, until in clip
    )
    return total > 0 and shared / total > SAME_MOMENTS


def preview_path(clip: str) -> str:
    """The marked copy that is watched on the trial, beside the clip."""
    return clip.removesuffix(".mp4") + ".preview.mp4"


@dataclass(frozen=True)
class StoredClip:
    r2_key: str
    manifest_key: str
    preview_r2_key: str | None
    bytes: int


def _stem(ctx: JobContext, name: str) -> str:
    return f"clips/{ctx.user_id}/{ctx.job_id}/{ctx.run_token}/{name}"


async def discard_files(ctx: JobContext, name: str, log: Any) -> None:
    """Only keys of this attempt's unpublished version, including a partial upload."""
    stem = _stem(ctx, name)
    for extension in (".mp4", ".manifest.json", ".jpg", ".preview.mp4"):
        try:
            await asyncio.to_thread(delete_file, stem + extension)
        except Exception as exc:
            log.warning("v4.cleanup_failed", version=name, error=type(exc).__name__)


async def store_files(ctx: JobContext, name: str, clip: str, manifest: str) -> StoredClip:
    """``name``: of the clip among the ones of its attempt."""
    stem = _stem(ctx, name)
    size = await asyncio.to_thread(upload_file, clip, f"{stem}.mp4")
    manifest_key = f"{stem}.manifest.json"
    ctx.storage_bytes += size + await asyncio.to_thread(
        upload_file, manifest, manifest_key, "application/json"
    )
    ctx.storage_bytes += await upload_poster(clip, f"{stem}.mp4")
    preview_key = None
    if ctx.on_trial:
        preview_key = f"{stem}.preview.mp4"
        ctx.storage_bytes += await asyncio.to_thread(upload_file, preview_path(clip), preview_key)
    return StoredClip(f"{stem}.mp4", manifest_key, preview_key, size)


@dataclass(frozen=True)
class ClipVersion:
    """What changes from one version of a clip to another, under the names of the clip's row."""

    hook_text: str | None
    rationale: str | None
    transcript_excerpt: str | None
    start_seconds: float
    end_seconds: float
    segments: list[dict[str, Any]]
    rendered_duration_seconds: float
    r2_key: str
    preview_r2_key: str | None
    bytes: int
    opens_on: str = ""  # how it begins, in a few words
    other_texts: list[str] = field(default_factory=list)  # that its top could wear as well
    checks: list[dict[str, Any]] = field(default_factory=list)  # each rule of its campaign


@dataclass(frozen=True)
class Rushes:
    """What a version is made again from once the video is gone (corrections.py)."""

    key: str
    words: list[dict[str, Any]]  # what it writes on its pictures (v4/respell.py)


@dataclass(frozen=True)
class Clip:
    idx: int
    title: str | None
    versions: list[ClipVersion]  # the first one is in use until its owner chooses
    score_total: int | None = None
    score_breakdown: dict[str, int] = field(default_factory=dict)
    visual_summary: str | None = None
    rushes: Mapping[int, Rushes] = field(default_factory=dict)  # by version, from 1


async def insert_clip(pool: asyncpg.Pool, ctx: JobContext, clip: Clip) -> None:
    shown = clip.versions[0]
    async with pool.acquire() as conn, conn.transaction():
        saved = await conn.fetchval(
            """
            insert into clips
              (job_id, user_id, idx, title, hook_text, rationale,
               visual_summary, transcript_excerpt,
               start_seconds, end_seconds, score_total, score_breakdown,
               segments, rendered_duration_seconds,
               r2_key, bytes, width, height, preview_r2_key, versions)
            select
               $1, $2, $3, $4, $5, $6,
               $7, $8,
               $9, $10, $11, $12::jsonb,
               $13::jsonb, $14,
               $15, $16, 1080, 1920, $17, $18::jsonb
            from jobs where id = $1 and worker_id = $19 and status = 'rendering'
            returning id
            """,
            ctx.job_id,
            ctx.user_id,
            clip.idx,
            clip.title,
            shown.hook_text,
            shown.rationale,
            clip.visual_summary,
            shown.transcript_excerpt,
            shown.start_seconds,
            shown.end_seconds,
            clip.score_total,
            json.dumps(clip.score_breakdown),
            json.dumps(shown.segments, ensure_ascii=False),
            shown.rendered_duration_seconds,
            shown.r2_key,
            shown.bytes,
            shown.preview_r2_key,
            json.dumps([asdict(version) for version in clip.versions], ensure_ascii=False),
            ctx.run_token,
        )
        if saved is None:
            raise JobStateError("job_ownership_lost", "Cannot publish a replaced attempt.")
        for version, rushes in clip.rushes.items():
            film = clip.versions[version - 1].r2_key
            await conn.execute(
                """insert into clip_words
                     (clip_id, version, user_id, job_id, words, rushes_key, manifest_key)
                   values ($1, $2, $3, $4, $5::jsonb, $6, $7)""",
                saved,
                version,
                ctx.user_id,
                ctx.job_id,
                json.dumps(rushes.words, ensure_ascii=False),
                rushes.key,
                film.removesuffix(".mp4") + ".manifest.json",
            )
