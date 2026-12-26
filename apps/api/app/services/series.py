"""Create and read a sequential series of existing single-source jobs."""

from __future__ import annotations

from urllib.parse import urlparse

import asyncpg

from ..schemas import SeriesCreate, SeriesOut
from . import credits as credits_svc
from . import jobs as jobs_svc
from . import video_links


def _canonical_video_url(url: str) -> str:
    if urlparse(url).hostname not in video_links.YOUTUBE_HOSTS:
        raise jobs_svc.JobError("unsupported_source", "Use YouTube video URLs for every source.")
    if video_links.youtube_id(url) is None:
        raise jobs_svc.JobError(
            "unsupported_source",
            "Use links to individual YouTube videos, not channels or playlists.",
        )
    return video_links.plain(url)


def _share(balance: int, *, sources: int, asked: int) -> list[int]:
    """Clips each source can expect, in order: one stays for every source after it.

    The worker shares again when a source's turn comes, with what the others left.
    """
    shares = []
    for waiting in reversed(range(sources)):
        shares.append(min(asked, balance - waiting))
        balance -= shares[-1]
    return shares


async def create_series(
    conn: asyncpg.Connection, *, user_id: str, payload: SeriesCreate
) -> SeriesOut:
    urls = [_canonical_video_url(str(url)) for url in payload.source_urls]
    if len(set(urls)) != len(urls):
        raise jobs_svc.JobError("duplicate_source", "Each source video must be different.")

    async with conn.transaction():
        # Serialise simultaneous submissions for this account.
        await conn.execute("select pg_advisory_xact_lock(hashtext($1))", user_id)
        sub = await jobs_svc._active_subscription(conn, user_id)
        if sub is None:
            raise jobs_svc.JobError("no_active_subscription", "An active subscription is required.")
        max_sources = int(sub["max_series_sources"])
        if len(urls) > max_sources:
            raise jobs_svc.JobError(
                "series_not_in_plan",
                "Multi-video series are not included in your plan."
                if max_sources == 1
                else f"Your plan allows up to {max_sources} videos per series.",
            )
        if payload.target_clip_count > int(sub["max_clips_per_video"]):
            raise jobs_svc.JobError(
                "clip_count_exceeded",
                f"Your plan allows up to {sub['max_clips_per_video']} clips per video.",
            )
        campaign_id = await jobs_svc.campaign_for(
            conn, user_id=user_id, campaign_id=payload.campaign_id, source_url=urls[0]
        )
        if await jobs_svc._concurrent_jobs(conn, user_id):
            raise jobs_svc.JobError(
                "concurrent_jobs_exceeded",
                "Finish the current job or series before starting another.",
            )
        balance = await credits_svc.get_balance(conn, user_id)
        if balance < len(urls):
            raise jobs_svc.JobError(
                "insufficient_credits", "At least one clip per source is required to start."
            )
        await jobs_svc.refuse_after_empty_videos(conn, user_id)

        series = await conn.fetchrow(
            """
            insert into clip_series (user_id, campaign_id)
            values ($1, $2)
            returning id, campaign_id, created_at
            """,
            user_id,
            campaign_id,
        )
        jobs = []
        clips = _share(balance, sources=len(urls), asked=payload.target_clip_count)
        for position, url in enumerate(urls):
            row = await conn.fetchrow(
                f"""
                insert into jobs
                  (user_id, campaign_id, series_id, series_position, source_url,
                   target_clip_count, look, status, current_step, credits_estimated)
                values ($1, $2, $3, $4, $5, $6, $7, 'queued', 'queued', $8)
                returning {jobs_svc._JOB_COLUMNS}
                """,
                user_id,
                campaign_id,
                series["id"],
                position,
                url,
                payload.target_clip_count,
                payload.look,
                clips[position],
            )
            jobs.append(jobs_svc._row_to_job_out(row))

    return SeriesOut(
        id=str(series["id"]),
        campaign_id=str(series["campaign_id"]),
        created_at=series["created_at"],
        jobs=jobs,
    )


async def get_series(
    conn: asyncpg.Connection, *, user_id: str, series_id: str
) -> SeriesOut | None:
    series = await conn.fetchrow(
        "select id, campaign_id, created_at from clip_series where id = $1 and user_id = $2",
        series_id,
        user_id,
    )
    if series is None:
        return None
    rows = await conn.fetch(
        f"""
        select {jobs_svc._JOB_COLUMNS}
          from jobs
         where series_id = $1 and user_id = $2
         order by series_position
        """,
        series_id,
        user_id,
    )
    return SeriesOut(
        id=str(series["id"]),
        campaign_id=str(series["campaign_id"]),
        created_at=series["created_at"],
        jobs=[jobs_svc._row_to_job_out(row) for row in rows],
    )
