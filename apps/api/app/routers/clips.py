import asyncio
import logging
import re
import unicodedata
from typing import Annotated
from uuid import UUID

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Query, status

from ..auth import CurrentUser, current_user
from ..db import get_pool
from ..schemas import ClipDownloadUrl, ClipPoster, ClipPosters, ClipPreviewUrl
from ..services import analytics
from ..services.storage import object_exists, presigned_get_url

router = APIRouter(prefix="/clips", tags=["clips"])
log = logging.getLogger(__name__)

DOWNLOAD_TTL_SECONDS = 600
PREVIEW_TTL_SECONDS = 600
POSTER_TTL_SECONDS = 3600
POSTERS_MAX = 100  # two pages of the clip list
POSTER_CHECKS = 16  # existence checks sent to the storage at once
DOWNLOAD_NAME_MAX = 80

# A completed clip owned by the caller, with what its file name and the trial
# lock need. Trial accounts (trial_entitlements) watch previews, not downloads.
_OWNED_CLIP_SQL = """
    select c.r2_key, c.idx, c.title, cp.name as campaign_name,
           exists (select 1 from trial_entitlements t where t.user_id = c.user_id)
             as trial_locked
      from clips c
      join jobs j on j.id = c.job_id
      left join campaigns cp on cp.id = j.campaign_id
     where c.id = $1 and c.user_id = $2 and j.status = 'completed'
"""


def _slug(text: str | None, limit: int) -> str:
    ascii_text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")[:limit].strip("-")


def download_filename(campaign_name: str | None, idx: int, title: str | None) -> str:
    """clipsfactory-<campaign>-<NN>-<title>.mp4: ASCII, 80 characters at most."""
    parts = ["clipsfactory", _slug(campaign_name, 24), f"{idx + 1:02d}"]
    stem = "-".join(part for part in parts if part)
    room = DOWNLOAD_NAME_MAX - len(stem) - len("-.mp4")
    title_slug = _slug(title, room)
    return f"{stem}-{title_slug}.mp4" if title_slug else f"{stem}.mp4"


async def _owned_clip(clip_id: UUID | str, user_id: str) -> asyncpg.Record:
    pool = get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(_OWNED_CLIP_SQL, str(clip_id), user_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="clip_not_found")
    return row


_OWNED_POSTERS_SQL = """
    select c.id, c.r2_key
      from clips c
      join jobs j on j.id = c.job_id
     where c.id = any($1::uuid[]) and c.user_id = $2 and j.status = 'completed'
"""


@router.get("/posters", response_model=ClipPosters)
async def clip_posters(
    ids: Annotated[list[UUID], Query(min_length=1, max_length=POSTERS_MAX)],
    user: CurrentUser = Depends(current_user),
) -> ClipPosters:
    """The still of each clip of a list, null when it has none. Clips of another
    account are left out. The worker stores it next to the MP4, as ``.jpg``."""
    async with get_pool().acquire() as conn:
        rows = await conn.fetch(_OWNED_POSTERS_SQL, [str(clip_id) for clip_id in ids], user.user_id)
    slots = asyncio.Semaphore(POSTER_CHECKS)

    async def poster(row: asyncpg.Record) -> ClipPoster:
        key = row["r2_key"].removesuffix(".mp4") + ".jpg"
        async with slots:
            try:
                stored = await asyncio.to_thread(object_exists, key)
            except Exception as exc:
                # A list without pictures is still a list.
                log.warning("poster_check_failed: %s", type(exc).__name__)
                stored = False
        url = presigned_get_url(key, expires_in=POSTER_TTL_SECONDS) if stored else None
        return ClipPoster(clip_id=row["id"], poster_url=url)

    return ClipPosters(
        posters=await asyncio.gather(*map(poster, rows)), expires_in_seconds=POSTER_TTL_SECONDS
    )


@router.get("/{clip_id}/preview", response_model=ClipPreviewUrl)
async def preview_clip(
    clip_id: UUID, user: CurrentUser = Depends(current_user)
) -> ClipPreviewUrl:
    """Inline playback for every owner, trial included. Not a download: the
    file is served without an attachment header and no clip_download is tracked."""
    row = await _owned_clip(clip_id, user.user_id)
    url = presigned_get_url(row["r2_key"], expires_in=PREVIEW_TTL_SECONDS)
    return ClipPreviewUrl(url=url, expires_in_seconds=PREVIEW_TTL_SECONDS)


@router.get("/{clip_id}/download", response_model=ClipDownloadUrl)
async def download_clip(
    clip_id: UUID, user: CurrentUser = Depends(current_user)
) -> ClipDownloadUrl:
    row = await _owned_clip(clip_id, user.user_id)
    if row["trial_locked"]:
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail={
                "code": "upgrade_required",
                "message": "Downloads come with a paid plan. The preview stays free.",
            },
        )

    url = presigned_get_url(
        row["r2_key"],
        expires_in=DOWNLOAD_TTL_SECONDS,
        download_filename=download_filename(row["campaign_name"], row["idx"], row["title"]),
    )
    analytics.fire_and_forget(
        analytics.track_with_pool(
            get_pool(),
            event_name="clip_download",
            source="api",
            user_id=user.user_id,
            properties={"clip_id": str(clip_id)},
        )
    )
    return ClipDownloadUrl(url=url, expires_in_seconds=DOWNLOAD_TTL_SECONDS)
