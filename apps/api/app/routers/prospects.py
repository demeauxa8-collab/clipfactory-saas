"""Winning a client: a profile and a video in, a clip and the words that go with it out.

The pages read their rows through Supabase, as they do for videos and clips. What changes goes
through here. An account the tool is not open to gets the answer of a page that does not exist.
"""

from uuid import UUID

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Request, status

from ..auth import CurrentUser, current_user
from ..db import get_pool
from ..rate_limit import LIMIT_CHANGES, LIMIT_JOBS_CREATE, limiter
from ..schemas import (
    LetterAsk,
    LetterAsked,
    LetterEdit,
    ProspectChange,
    ProspectCreate,
    ProspectOut,
    ProspectSent,
    ProspectVideo,
    SenderIn,
)
from ..services import billing as billing_svc
from ..services import jobs as jobs_svc
from ..services import prospects as svc
from ..settings import get_settings

router = APIRouter(prefix="/prospects", tags=["prospects"])

NOT_FOUND = HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="prospect_not_found")


def open_to(user_id: str) -> bool:
    allowed = {one.strip() for one in get_settings().prospects_for.split(",")}
    return "everyone" in allowed or user_id in allowed


async def a_seller(user: CurrentUser = Depends(current_user)) -> CurrentUser:
    if not open_to(user.user_id):
        raise NOT_FOUND
    return user


def _not_made(exc: jobs_svc.JobError) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS
        if exc.code == "trials_full"
        else status.HTTP_422_UNPROCESSABLE_ENTITY,
        detail=exc.detail(),
    )


def _refused(exc: svc.ProspectError) -> HTTPException:
    codes = {
        "already_yours": status.HTTP_409_CONFLICT,
        "too_many_letters": status.HTTP_429_TOO_MANY_REQUESTS,
        "letters_full": status.HTTP_429_TOO_MANY_REQUESTS,
    }
    return HTTPException(
        status_code=codes.get(exc.detail["code"], status.HTTP_422_UNPROCESSABLE_ENTITY),
        detail=exc.detail,
    )


@router.post("", response_model=ProspectOut, status_code=status.HTTP_201_CREATED)
@limiter.limit(LIMIT_JOBS_CREATE)
async def add(
    request: Request, payload: ProspectCreate, user: CurrentUser = Depends(a_seller)
) -> ProspectOut:
    pool = get_pool()
    await billing_svc.refresh_if_behind(pool, user_id=user.user_id)
    async with pool.acquire() as conn:
        try:
            return await svc.add(
                conn, user_id=user.user_id, profile=payload.profile, video=payload.video
            )
        except svc.ProspectError as exc:
            raise _refused(exc) from exc
        except jobs_svc.JobError as exc:
            raise _not_made(exc) from exc


@router.put("/{prospect_id}/video", response_model=ProspectOut)
@limiter.limit(LIMIT_JOBS_CREATE)
async def another_video(
    request: Request,
    prospect_id: UUID,
    payload: ProspectVideo,
    user: CurrentUser = Depends(a_seller),
) -> ProspectOut:
    pool = get_pool()
    await billing_svc.refresh_if_behind(pool, user_id=user.user_id)
    async with pool.acquire() as conn:
        try:
            changed = await svc.another_video(
                conn, user_id=user.user_id, prospect_id=str(prospect_id), video=payload.video
            )
        except jobs_svc.JobError as exc:
            raise _not_made(exc) from exc
    if changed is None:
        raise NOT_FOUND
    return changed


@router.put("/sender", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit(LIMIT_CHANGES)
async def introduce(
    request: Request, payload: SenderIn, user: CurrentUser = Depends(a_seller)
) -> None:
    async with get_pool().acquire() as conn:
        await svc.introduce(conn, user_id=user.user_id, payload=payload)


@router.patch("/{prospect_id}", response_model=ProspectOut)
@limiter.limit(LIMIT_CHANGES)
async def change(
    request: Request,
    prospect_id: UUID,
    payload: ProspectChange,
    user: CurrentUser = Depends(a_seller),
) -> ProspectOut:
    async with get_pool().acquire() as conn:
        changed = await svc.change(
            conn, user_id=user.user_id, prospect_id=str(prospect_id), payload=payload
        )
    if changed is None:
        raise NOT_FOUND
    return changed


@router.delete("/{prospect_id}", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit(LIMIT_CHANGES)
async def forget(
    request: Request, prospect_id: UUID, user: CurrentUser = Depends(a_seller)
) -> None:
    async with get_pool().acquire() as conn:
        if not await svc.forget(conn, user_id=user.user_id, prospect_id=str(prospect_id)):
            raise NOT_FOUND


@router.post("/{prospect_id}/sent", response_model=ProspectOut)
@limiter.limit(LIMIT_CHANGES)
async def sent(
    request: Request,
    prospect_id: UUID,
    payload: ProspectSent,
    user: CurrentUser = Depends(a_seller),
) -> ProspectOut:
    async with get_pool().acquire() as conn:
        noted = await svc.sent(
            conn,
            user_id=user.user_id,
            prospect_id=str(prospect_id),
            network=payload.network,
            today=payload.today,
            letter_id=str(payload.letter_id) if payload.letter_id else None,
            at=payload.at,
        )
    if noted is None:
        raise NOT_FOUND
    return noted


@router.delete("/{prospect_id}/sent/{letter_id}", response_model=ProspectOut)
@limiter.limit(LIMIT_CHANGES)
async def not_sent(
    request: Request, prospect_id: UUID, letter_id: UUID, user: CurrentUser = Depends(a_seller)
) -> ProspectOut:
    """Said too soon, or pressed by mistake: the message is there to be sent again."""
    async with get_pool().acquire() as conn:
        back = await svc.not_sent(
            conn, user_id=user.user_id, prospect_id=str(prospect_id), letter_id=str(letter_id)
        )
    if back is None:
        raise NOT_FOUND
    return back


@router.post(
    "/{prospect_id}/letters", response_model=LetterAsked, status_code=status.HTTP_202_ACCEPTED
)
@limiter.limit(LIMIT_CHANGES)
async def ask_letter(
    request: Request, prospect_id: UUID, payload: LetterAsk, user: CurrentUser = Depends(a_seller)
) -> LetterAsked:
    async with get_pool().acquire() as conn:
        try:
            made = await svc.ask_letter(
                conn,
                user_id=user.user_id,
                prospect_id=str(prospect_id),
                kind=payload.kind,
                network=payload.network,
                wish=payload.wish,
                answer=payload.answer,
            )
        except svc.ProspectError as exc:
            raise _refused(exc) from exc
    if made is None:
        raise NOT_FOUND
    return LetterAsked(id=made)


@router.patch("/letters/{letter_id}", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit(LIMIT_CHANGES)
async def edit_letter(
    request: Request, letter_id: UUID, payload: LetterEdit, user: CurrentUser = Depends(a_seller)
) -> None:
    async with get_pool().acquire() as conn:
        try:
            kept = await svc.edit_letter(
                conn,
                user_id=user.user_id,
                letter_id=str(letter_id),
                at=payload.at,
                text=payload.text,
                subject=payload.subject,
            )
        except asyncpg.CheckViolationError as exc:
            raise HTTPException(status_code=422, detail="letter_too_long") from exc
    if not kept:
        raise NOT_FOUND
