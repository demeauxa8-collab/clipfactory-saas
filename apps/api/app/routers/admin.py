"""The page of the person who runs ClipFactory. Only profiles.is_admin = true gets an answer.

It reads rows of every customer: nothing here is ever served to anybody else.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict

from ..auth import CurrentUser, admin_required
from ..db import get_pool
from ..rate_limit import LIMIT_CHANGES, limiter
from ..services import owner

router = APIRouter(prefix="/admin", tags=["admin"])

Step = Literal["signed", "sent", "received", "kept", "paying"]
Among = Literal["signed", "sent", "received", "kept", "wanting", "unpaid", "ending"]


class PathStep(BaseModel):
    step: Step
    people: int
    stopped: int  # went no further


class Money(BaseModel):
    monthly_cents: int  # euros: what the active plans bring in a month
    wanting: int
    unpaid: int
    ending: int
    ai_cents: float  # dollars, an estimate: this month, everybody's videos and messages
    clips: int
    clips_before: int


class Stuck(BaseModel):
    videos: int
    since: datetime


class Report(BaseModel):
    id: int
    message: str
    page: str
    status: str
    created_at: datetime
    email: str


class LastVideo(BaseModel):
    id: str
    source_url: str
    source_title: str | None
    email: str
    status: str
    error_code: str | None
    error_message: str | None
    queued_at: datetime


class Video(LastVideo):
    source_channel: str | None
    current_step: str | None
    finished_at: datetime | None
    cost_cents: int | None
    clips: int


class Person(BaseModel):
    id: str
    email: str
    trade: str | None
    joined_at: datetime
    here_at: datetime | None
    clips_left: int
    plan: str | None
    paid_status: str | None
    ending: bool | None
    videos: int
    clips: int
    step: Step
    wants_plan: bool


class VideoSettled(BaseModel):
    model_config = ConfigDict(extra="forbid")
    settled: bool


class Space(BaseModel):
    path: list[PathStep]
    signed_new: int  # in the last seven days
    money: Money
    stuck: Stuck | None
    reports: list[Report]
    left_empty: list[LastVideo]
    people: list[Person]
    among: list[Person] | None  # the people behind the number that was pressed
    videos: list[Video]


class ReportFiled(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["new", "working", "fixed", "closed"]


@router.get("/space", response_model=Space)
async def space(
    among: Among | None = None,
    people: int = Query(default=100, ge=1, le=500),
    videos: int = Query(default=20, ge=1, le=100),
    user: CurrentUser = Depends(admin_required),
) -> Space:
    async with get_pool().acquire() as conn:
        return Space(**await owner.look(conn, among=among, people=people, videos=videos))


@router.patch("/reports/{report_id}", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit(LIMIT_CHANGES)
async def file_report(
    request: Request,
    report_id: int,
    payload: ReportFiled,
    user: CurrentUser = Depends(admin_required),
) -> None:
    async with get_pool().acquire() as conn:
        if not await owner.file_report(conn, report_id, payload.status):
            raise HTTPException(status_code=404, detail="report_not_found")


@router.put("/videos/{job_id}/settled", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit(LIMIT_CHANGES)
async def settle_video(
    request: Request,
    job_id: UUID,
    payload: VideoSettled,
    user: CurrentUser = Depends(admin_required),
) -> None:
    async with get_pool().acquire() as conn:
        if not await owner.settle_video(conn, user.user_id, job_id, payload.settled):
            raise HTTPException(status_code=404, detail="job_not_found")
