from urllib.parse import urlparse
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status

from ..auth import CurrentUser, current_user
from ..db import get_pool
from ..rate_limit import LIMIT_CHANGES, LIMIT_JOBS_CREATE, limiter
from ..schemas import DossierChanges, JobCreate, JobOut, JobWaiting, JobWithClips
from ..services import analytics, dossiers, service_state
from ..services import billing as billing_svc
from ..services import clips as clips_svc
from ..services import jobs as jobs_svc

router = APIRouter(prefix="/jobs", tags=["jobs"])


def _url_host(url: str) -> str:
    try:
        return urlparse(url).hostname or "unknown"
    except ValueError:
        return "unknown"


@router.get("", response_model=list[JobOut])
async def list_jobs(user: CurrentUser = Depends(current_user)) -> list[JobOut]:
    pool = get_pool()
    async with pool.acquire() as conn:
        return await jobs_svc.list_jobs(conn, user.user_id)


@router.post("", response_model=JobOut, status_code=status.HTTP_201_CREATED)
@limiter.limit(LIMIT_JOBS_CREATE)
async def create_job(
    request: Request, payload: JobCreate, user: CurrentUser = Depends(current_user)
) -> JobOut:
    pool = get_pool()
    await billing_svc.refresh_if_behind(pool, user_id=user.user_id)
    async with pool.acquire() as conn:
        try:
            job = await jobs_svc.create_job(conn, user_id=user.user_id, payload=payload)
        except jobs_svc.JobError as exc:
            raise HTTPException(
                # Nothing is wrong with the request: it is one too many for today.
                status_code=status.HTTP_429_TOO_MANY_REQUESTS
                if exc.code == "trials_full"
                else status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=exc.detail(),
            ) from exc
    analytics.fire_and_forget(
        analytics.track_with_pool(
            pool,
            event_name="job_created",
            source="api",
            user_id=user.user_id,
            properties={
                "job_id": job.id,
                "campaign_id": job.campaign_id,
                "target_clip_count": job.target_clip_count,
                "source_host": _url_host(str(payload.source_url)),
            },
        )
    )
    return job


@router.get("/{job_id}", response_model=JobWithClips)
async def get_job(job_id: UUID, user: CurrentUser = Depends(current_user)) -> JobWithClips:
    pool = get_pool()
    async with pool.acquire() as conn:
        job = await jobs_svc.get_job(conn, user.user_id, str(job_id))
        if job is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="job_not_found")

        clips = await clips_svc.of_job(conn, user_id=user.user_id, job_id=str(job_id))
        ahead = await jobs_svc.videos_ahead(conn, str(job_id)) if job.status == "queued" else None

    waiting = None
    if ahead is not None:
        worker = await service_state.worker_status()
        waiting = JobWaiting(ahead=ahead, service=worker["state"])  # type: ignore[arg-type]
    return JobWithClips(job=job, clips=clips, waiting=waiting)


@router.patch("/{job_id}/dossier", response_model=DossierChanges)
@limiter.limit(LIMIT_CHANGES)
async def correct_dossier(
    request: Request,
    job_id: UUID,
    changes: DossierChanges,
    user: CurrentUser = Depends(current_user),
) -> DossierChanges:
    pool = get_pool()
    async with pool.acquire() as conn:
        kept = await dossiers.correct(
            conn, user_id=user.user_id, job_id=str(job_id), changes=changes
        )
    if kept is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="dossier_not_found")
    analytics.fire_and_forget(
        analytics.track_with_pool(
            pool,
            event_name="dossier_corrected",
            source="api",
            user_id=user.user_id,
            properties={"job_id": str(job_id), "fields": sorted(changes.model_fields_set)},
        )
    )
    return kept


@router.post("/{job_id}/cancel", response_model=JobOut)
@limiter.limit(LIMIT_CHANGES)
async def cancel_job(
    request: Request, job_id: UUID, user: CurrentUser = Depends(current_user)
) -> JobOut:
    async with get_pool().acquire() as conn:
        canceled = await jobs_svc.cancel_job(conn, user.user_id, str(job_id))
        if canceled is not None:
            return canceled
        if await jobs_svc.get_job(conn, user.user_id, str(job_id)) is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="job_not_found")
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={"code": "not_waiting", "message": "This video is no longer waiting."},
    )
