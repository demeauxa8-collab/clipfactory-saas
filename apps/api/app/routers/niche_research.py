from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request

from ..auth import CurrentUser, current_user
from ..db import get_pool
from ..niche_schemas import ResearchCreate, ResearchDecisions, ResearchDetailOut, ResearchRunOut
from ..niche_settings import get_niche_settings
from ..rate_limit import limiter
from ..services import niche_research as service
from ..settings import get_settings

router = APIRouter(tags=["niche-research"])


def _http_error(exc: service.NicheError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail={"code": exc.code, "message": str(exc)})


@router.post("/campaigns/{id}/niche-research", status_code=202, response_model=ResearchRunOut)
@limiter.limit(lambda: get_niche_settings().niche_rate_limit)
async def create_research(
    id: UUID, request: Request, payload: ResearchCreate, user: CurrentUser = Depends(current_user)
):
    try:
        async with get_pool().acquire() as conn:
            run = await service.create_research(
                conn,
                user_id=user.user_id,
                campaign_id=id,
                lang=payload.lang,
                inspiration_urls=payload.inspiration_urls,
                settings=get_niche_settings(),
            )
        if run["status"] == "queued":
            await service.enqueue_research(run["id"], get_settings().redis_url)
        return run
    except service.NicheError as exc:
        raise _http_error(exc) from exc


@router.get("/niche-research/{run_id}", response_model=ResearchDetailOut)
async def get_research(run_id: UUID, user: CurrentUser = Depends(current_user)):
    try:
        async with get_pool().acquire() as conn:
            return await service.get_research(conn, user_id=user.user_id, run_id=run_id)
    except service.NicheError as exc:
        raise _http_error(exc) from exc


@router.post("/niche-research/{run_id}/decisions", response_model=ResearchDetailOut)
async def save_decisions(
    run_id: UUID, payload: ResearchDecisions, user: CurrentUser = Depends(current_user)
):
    try:
        async with get_pool().acquire() as conn:
            return await service.save_decisions(
                conn, user_id=user.user_id, run_id=run_id, payload=payload
            )
    except service.NicheError as exc:
        raise _http_error(exc) from exc
