import asyncio
import logging
import re
import unicodedata
from typing import Annotated
from uuid import UUID

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from ..auth import CurrentUser, current_user
from ..db import get_pool
from ..rate_limit import LIMIT_CHANGES, limiter
from ..schemas import (
    VERSIONS_MAX,
    ClipDownloadUrl,
    ClipOut,
    ClipPoster,
    ClipPosters,
    ClipPreviewUrl,
    ClipVersionChoice,
    WordEdits,
    WordEditsTaken,
)
from ..services import analytics, corrections
from ..services import clips as clips_svc
from ..services.storage import object_exists, presigned_get_url

router = APIRouter(prefix="/clips", tags=["clips"])
log = logging.getLogger(__name__)

DOWNLOAD_TTL_SECONDS = 600
PREVIEW_TTL_SECONDS = 600
POSTER_TTL_SECONDS = 3600
POSTERS_MAX = 100  # two pages of the clip list
POSTER_CHECKS = 16  # existence checks sent to the storage at once
DOWNLOAD_NAME_MAX = 80

VersionNumber = Annotated[int | None, Query(ge=1, le=VERSIONS_MAX)]

# A clip owned by the caller, with what its file name and the trial lock need: in the
# version in use, or in the one asked for. Its row exists once the file is rendered,
# checked and stored, so it can be watched while the video's other clips are still being made.
# An account on the trial (trial_entitlements) is only ever given links to the marked
# copy of its clips: whatever a link plays, it also saves.
_OWNED_CLIP_SQL = """
    select case when $3::int is null then c.r2_key
                else asked.version ->> 'r2_key' end as r2_key,
           case when $3::int is null then c.preview_r2_key
                else asked.version ->> 'preview_r2_key' end as preview_r2_key,
           c.idx, c.title, cp.name as campaign_name,
           exists (select 1 from trial_entitlements t where t.user_id = c.user_id)
             as trial_locked
      from clips c
      join jobs j on j.id = c.job_id
      left join campaigns cp on cp.id = j.campaign_id
     cross join lateral (select c.versions -> ($3::int - 1) as version) asked
     where c.id = $1 and c.user_id = $2 and ($3::int is null or asked.version is not null)
"""


def _slug(text: str | None, limit: int) -> str:
    ascii_text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")[:limit].strip("-")


def download_filename(
    campaign_name: str | None, idx: int, title: str | None, version: int | None = None
) -> str:
    """clipsfactory-<campaign>-<NN>-<title>.mp4: ASCII, 80 characters at most. A version that
    was asked for says so (<NN>-v2): both can sit in one folder."""
    number = f"{idx + 1:02d}" + (f"-v{version}" if version else "")
    parts = ["clipsfactory", _slug(campaign_name, 24), number]
    stem = "-".join(part for part in parts if part)
    room = DOWNLOAD_NAME_MAX - len(stem) - len("-.mp4")
    title_slug = _slug(title, room)
    return f"{stem}-{title_slug}.mp4" if title_slug else f"{stem}.mp4"


def _not_found() -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="clip_not_found")


async def _owned_clip(clip_id: UUID | str, user_id: str, version: int | None) -> asyncpg.Record:
    pool = get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(_OWNED_CLIP_SQL, str(clip_id), user_id, version)
    if row is None:
        raise _not_found()
    return row


def _upgrade_required(message: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_402_PAYMENT_REQUIRED,
        detail={"code": "upgrade_required", "message": message},
    )


# With the film of the other version, when the clip has one.
_OWNED_POSTERS_SQL = """
    select id, r2_key,
           (select version ->> 'r2_key'
              from jsonb_array_elements(versions) version
             where version ->> 'r2_key' <> r2_key
             limit 1) as other_key
      from clips
     where id = any($1::uuid[]) and user_id = $2
"""


def _poster_key(r2_key: str) -> str:
    """The worker stores the still of a film next to it."""
    return r2_key.removesuffix(".mp4") + ".jpg"


@router.get("/posters", response_model=ClipPosters)
async def clip_posters(
    ids: Annotated[list[UUID], Query(min_length=1, max_length=POSTERS_MAX)],
    user: CurrentUser = Depends(current_user),
) -> ClipPosters:
    """The still of each clip of a list, null when it has none. Clips of another
    account are left out."""
    async with get_pool().acquire() as conn:
        rows = await conn.fetch(_OWNED_POSTERS_SQL, [str(clip_id) for clip_id in ids], user.user_id)
    slots = asyncio.Semaphore(POSTER_CHECKS)

    async def poster(row: asyncpg.Record) -> ClipPoster:
        key = _poster_key(row["r2_key"])
        async with slots:
            try:
                stored = await asyncio.to_thread(object_exists, key)
            except Exception as exc:
                # A list without pictures is still a list.
                log.warning("poster_check_failed: %s", type(exc).__name__)
                stored = False
        # A clip that has versions was made after posters existed: nothing to check.
        other = _poster_key(row["other_key"]) if stored and row["other_key"] else None
        return ClipPoster(
            clip_id=row["id"],
            poster_url=presigned_get_url(key, expires_in=POSTER_TTL_SECONDS) if stored else None,
            other_url=presigned_get_url(other, expires_in=POSTER_TTL_SECONDS) if other else None,
        )

    return ClipPosters(
        posters=await asyncio.gather(*map(poster, rows)), expires_in_seconds=POSTER_TTL_SECONDS
    )


@router.get("/{clip_id}/preview", response_model=ClipPreviewUrl)
async def preview_clip(
    clip_id: UUID, user: CurrentUser = Depends(current_user), version: VersionNumber = None
) -> ClipPreviewUrl:
    """Inline playback for every owner, of the marked copy on the trial. Not a download:
    the file is served without an attachment header and no clip_download is tracked."""
    row = await _owned_clip(clip_id, user.user_id, version)
    key = row["preview_r2_key"] if row["trial_locked"] else row["r2_key"]
    if key is None:  # made on a plan, whose payment has gone back since
        raise _upgrade_required("This clip was made on a paid plan.")
    return ClipPreviewUrl(
        url=presigned_get_url(key, expires_in=PREVIEW_TTL_SECONDS),
        poster_url=presigned_get_url(_poster_key(row["r2_key"]), expires_in=PREVIEW_TTL_SECONDS),
        expires_in_seconds=PREVIEW_TTL_SECONDS,
    )


@router.get("/{clip_id}/download", response_model=ClipDownloadUrl)
async def download_clip(
    clip_id: UUID, user: CurrentUser = Depends(current_user), version: VersionNumber = None
) -> ClipDownloadUrl:
    row = await _owned_clip(clip_id, user.user_id, version)
    if row["trial_locked"]:
        raise _upgrade_required("Downloads come with a paid plan. The preview stays free.")

    url = presigned_get_url(
        row["r2_key"],
        expires_in=DOWNLOAD_TTL_SECONDS,
        download_filename=download_filename(
            row["campaign_name"], row["idx"], row["title"], version
        ),
    )
    analytics.fire_and_forget(
        analytics.track_with_pool(
            get_pool(),
            event_name="clip_download",
            source="api",
            user_id=user.user_id,
            properties={"clip_id": str(clip_id), "version": version},
        )
    )
    return ClipDownloadUrl(url=url, expires_in_seconds=DOWNLOAD_TTL_SECONDS)


@router.post("/{clip_id}/version", response_model=ClipOut)
@limiter.limit(LIMIT_CHANGES)
async def choose_version(
    request: Request,
    clip_id: UUID,
    choice: ClipVersionChoice,
    user: CurrentUser = Depends(current_user),
) -> ClipOut:
    """Keep one of the versions of a clip. The others stay: the owner can change their mind."""
    pool = get_pool()
    async with pool.acquire() as conn:
        clip = await clips_svc.choose_version(
            conn, user_id=user.user_id, clip_id=str(clip_id), version=choice.version
        )
    if clip is None:
        raise _not_found()
    analytics.fire_and_forget(
        analytics.track_with_pool(
            pool,
            event_name="clip_version_chosen",
            source="api",
            user_id=user.user_id,
            properties={
                "clip_id": str(clip_id),
                "version": choice.version,
                "of": len(clip.versions),
            },
        )
    )
    return clip


@router.post("/words", response_model=WordEditsTaken)
@limiter.limit(LIMIT_CHANGES)
async def correct_words(
    request: Request, asked: WordEdits, user: CurrentUser = Depends(current_user)
) -> WordEditsTaken:
    """Put words right in clips that are delivered. Each keeps its film until the next is ready."""
    if not corrections.allowed(user.user_id):
        raise _not_found()
    pool = get_pool()
    async with pool.acquire() as conn:
        try:
            films = await corrections.ask(conn, user_id=user.user_id, edits=asked.edits)
        except corrections.CorrectionError as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, detail=exc.detail) from exc
    if films is None:
        raise _not_found()
    first = asked.edits[0]
    analytics.fire_and_forget(
        analytics.track_with_pool(
            pool,
            event_name="clip_words_corrected",
            source="api",
            user_id=user.user_id,
            properties={
                "clip_id": str(first.clip_id),
                "version": first.version,
                "words": len(asked.edits),
                "films": films,
            },
        )
    )
    return WordEditsTaken(films=films)
