from __future__ import annotations

import base64
import hashlib
import json
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import AwareDatetime, Field, ValidationError, model_validator

from .. import db
from ..services.storage import presigned_get_url
from .access import OrganizationAccess, active_organization, allows, fail, require_role
from .catalog import document, owned_row
from .schemas import Payload
from .settings import get_agency_settings
from .trial import trial_locked
from .workflow import WorkflowStatus, can_transition

router = APIRouter(prefix="/library", tags=["clip library"])
Tag = Annotated[str, Field(min_length=1, max_length=40)]

LAUNCHED_BY = """(select jsonb_build_object('user_id',u.user_id,'full_name',u.full_name)
    from public.profiles u where u.user_id=j.user_id) as launched_by"""


class LibraryFilters(Payload):
    client_id: UUID | None = None
    campaign_id: UUID | None = None
    status: WorkflowStatus | None = None
    score_min: int | None = Field(default=None, ge=0, le=100)
    score_max: int | None = Field(default=None, ge=0, le=100)
    duration_min: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    duration_max: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    created_from: AwareDatetime | None = None
    created_to: AwareDatetime | None = None
    tags: list[Tag] = Field(default_factory=list, max_length=20)
    assignee_user_id: UUID | None = None
    text: str | None = Field(default=None, max_length=200)
    sort: Literal["created_desc", "created_asc", "score_desc", "score_asc"] = "created_desc"
    limit: int = Field(default=50, ge=1, le=50)
    cursor: str | None = Field(default=None, max_length=2048)

    @model_validator(mode="after")
    def ranges(self):
        for low, high in (
            (self.score_min, self.score_max),
            (self.duration_min, self.duration_max),
            (self.created_from, self.created_to),
        ):
            if low is not None and high is not None and low > high:
                raise ValueError("Invalid filter range")
        return self


class Cursor(Payload):
    org_id: UUID
    fingerprint: str
    created_at: AwareDatetime
    id: UUID
    score: int = Field(ge=-1, le=100)


def _fingerprint(filters: LibraryFilters) -> str:
    return hashlib.sha256(filters.model_dump_json(exclude={"cursor", "limit"}).encode()).hexdigest()


async def _check_filters(conn, org, filters):
    if filters.client_id:
        await owned_row(conn, "clients", filters.client_id, org.org_id)
    if filters.campaign_id:
        await owned_row(conn, "campaigns", filters.campaign_id, org.org_id)
    if filters.assignee_user_id:
        if not await conn.fetchval(
            "select 1 from public.organization_members where org_id=$1 and user_id=$2",
            org.org_id,
            filters.assignee_user_id,
        ):
            fail("member_not_found", "Member not found.")


@router.get("/clips")
async def list_library_clips(
    filters: Annotated[LibraryFilters, Query()],
    org: OrganizationAccess = Depends(active_organization),
):
    args = [org.org_id]
    predicates = ["p.org_id=$1", "j.status='completed'"]

    def add(expression, value):
        args.append(value)
        predicates.append(expression.format(n=len(args)))

    for expression, value in (
        ("p.client_id=${n}", filters.client_id),
        ("p.id=${n}", filters.campaign_id),
        ("c.workflow_status=${n}", filters.status),
        ("c.score_total>=${n}", filters.score_min),
        ("c.score_total<=${n}", filters.score_max),
        ("coalesce(c.rendered_duration_seconds,c.duration_seconds)>=${n}", filters.duration_min),
        ("coalesce(c.rendered_duration_seconds,c.duration_seconds)<=${n}", filters.duration_max),
        ("c.created_at>=${n}", filters.created_from),
        ("c.created_at<=${n}", filters.created_to),
        ("c.assignee_user_id=${n}", filters.assignee_user_id),
        ("c.tags @> ${n}::text[]", filters.tags or None),
    ):
        if value is not None:
            add(expression, value)
    if filters.text:
        escaped = filters.text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        add("(c.title ilike ${n} or c.hook_text ilike ${n})", "%" + escaped + "%")
    score_sort = filters.sort.startswith("score")
    ascending = filters.sort.endswith("asc")
    comparison = ">" if ascending else "<"
    if filters.cursor:
        try:
            cursor = Cursor.model_validate_json(
                base64.urlsafe_b64decode(filters.cursor + "=" * (-len(filters.cursor) % 4))
            )
        except (ValueError, ValidationError) as exc:
            from fastapi import HTTPException

            raise HTTPException(
                422, detail={"code": "invalid_cursor", "message": "Invalid cursor."}
            ) from exc
        if cursor.org_id != org.org_id or cursor.fingerprint != _fingerprint(filters):
            fail("invalid_cursor", "Cursor does not match these filters.", 422)
        if score_sort:
            args.append(cursor.score)
            col = "coalesce(c.score_total,-1),c.created_at,c.id"
            rhs = f"${len(args)},"
        else:
            col = "c.created_at,c.id"
            rhs = ""
        args.extend([cursor.created_at, cursor.id])
        predicates.append(f"({col}) {comparison} ({rhs}${len(args)-1},${len(args)})")
    direction = "asc" if ascending else "desc"
    ordering = (
        f"coalesce(c.score_total,-1) {direction}," if score_sort else ""
    ) + f"c.created_at {direction},c.id {direction}"
    args.append(filters.limit + 1)
    async with db.get_pool().acquire() as conn:
        await _check_filters(conn, org, filters)
        rows = await conn.fetch(
            f"""
            select c.id,c.job_id,c.title,c.hook_text,c.rationale,c.transcript_excerpt,
            c.duration_seconds,c.rendered_duration_seconds,c.score_total,c.score_breakdown,
            c.workflow_status,
            c.assignee_user_id,c.tags,c.internal_note,c.created_at,p.id as campaign_id,p.name as
            campaign_name,p.client_id,{LAUNCHED_BY}
            from public.clips c join public.jobs j on j.id=c.job_id join public.campaigns p on
            p.id=j.campaign_id
            where {' and '.join(predicates)} order by {ordering} limit ${len(args)}
            """,
            *args,
        )
    more = len(rows) > filters.limit
    rows = rows[: filters.limit]
    next_cursor = None
    if more:
        last = rows[-1]
        value = Cursor(
            org_id=org.org_id,
            fingerprint=_fingerprint(filters),
            created_at=last["created_at"],
            id=last["id"],
            score=last["score_total"] if last["score_total"] is not None else -1,
        )
        next_cursor = (
            base64.urlsafe_b64encode(value.model_dump_json().encode()).decode().rstrip("=")
        )
    return {"items": [document(r) for r in rows], "next_cursor": next_cursor}


@router.get("/videos")
async def list_library_videos(
    campaign_id: UUID | None = None,
    after: UUID | None = None,
    limit: int = Query(default=50, ge=1, le=50),
    org: OrganizationAccess = Depends(active_organization),
):
    """The videos of the whole team, newest first, running and failed ones included."""
    position = "j.created_at,coalesce(j.series_position,0),j.id"
    async with db.get_pool().acquire() as conn:
        if campaign_id:
            await owned_row(conn, "campaigns", campaign_id, org.org_id)
        rows = await conn.fetch(
            f"""
            select j.id,j.campaign_id,p.name as campaign_name,p.client_id,j.series_id,
            j.series_position,j.source_url,j.target_clip_count,j.status,j.current_step,
            j.duration_seconds,j.credits_charged,j.error_code,j.error_message,j.queued_at,
            j.started_at,j.finished_at,{LAUNCHED_BY},
            (select count(*) from public.clips c where c.job_id=j.id and
            j.status='completed')::integer as clip_count
            from public.jobs j join public.campaigns p on p.id=j.campaign_id
            where p.org_id=$1 and ($2::uuid is null or p.id=$2) and ($3::uuid is null or
            ({position})<(select {position} from public.jobs j join public.campaigns p on
            p.id=j.campaign_id where j.id=$3 and p.org_id=$1))
            order by j.created_at desc,coalesce(j.series_position,0) desc,j.id desc limit $4
            """,
            org.org_id,
            campaign_id,
            after,
            limit + 1,
        )
    more = len(rows) > limit
    rows = rows[:limit]
    return {
        "items": [document(r) for r in rows],
        "next_after": rows[-1]["id"] if more else None,
    }


@router.get("/clips/{clip_id}")
async def get_library_clip(clip_id: UUID, org: OrganizationAccess = Depends(active_organization)):
    """One clip: how to watch it, who made it, and what the team and the client think of it."""
    async with db.get_pool().acquire() as conn:
        row = await conn.fetchrow(
            f"""
            select c.id,c.job_id,c.idx,c.title,c.hook_text,c.rationale,c.transcript_excerpt,
            c.segments,c.start_seconds,c.end_seconds,c.duration_seconds,
            c.rendered_duration_seconds,c.width,c.height,c.score_total,c.score_breakdown,
            c.workflow_status,c.assignee_user_id,c.tags,c.internal_note,c.created_at,c.r2_key,
            p.id as campaign_id,p.name as campaign_name,p.client_id,j.source_url,{LAUNCHED_BY}
            from public.clips c join public.jobs j on j.id=c.job_id join public.campaigns p on
            p.id=j.campaign_id
            where c.id=$1 and p.org_id=$2 and j.status='completed'
            """,
            clip_id,
            org.org_id,
        )
        if row is None:
            fail("clip_not_found", "Clip not found.")
        feedback = await conn.fetch(
            """
            select f.user_id,u.full_name,f.kind,f.note,f.created_at
            from public.campaign_feedback f join public.profiles u on u.user_id=f.user_id
            where f.clip_id=$1 order by f.created_at,f.id
            """,
            clip_id,
        )
        reviews = await conn.fetch(
            """
            select r.id,r.reviewer_name,r.status,r.comment,r.created_at
            from public.clip_reviews r join public.review_links l on l.id=r.review_link_id
            where r.clip_id=$1 and l.org_id=$2 order by r.created_at,r.id
            """,
            clip_id,
            org.org_id,
        )
        locked = await trial_locked(conn, [clip_id])
    clip = document(row)
    key = clip.pop("r2_key")
    ttl = get_agency_settings().preview_ttl_seconds
    return {
        **clip,
        "preview_url": presigned_get_url(key, expires_in=ttl),
        "preview_expires_in_seconds": ttl,
        "downloadable": allows(org.role, "editor") and not locked,
        "feedback": [dict(r) for r in feedback],
        "reviews": [dict(r) for r in reviews],
    }


class BulkUpdate(Payload):
    clip_ids: list[UUID] = Field(min_length=1, max_length=200)
    workflow_status: WorkflowStatus | None = None
    assignee_user_id: UUID | None = None
    add_tags: list[Tag] = Field(default_factory=list, max_length=20)
    remove_tags: list[Tag] = Field(default_factory=list, max_length=20)
    internal_note: str | None = Field(default=None, max_length=5000)
    reason: str = Field(default="", max_length=500)

    @model_validator(mode="after")
    def operation(self):
        if len(set(self.clip_ids)) != len(self.clip_ids):
            raise ValueError("Duplicate clip IDs")
        if not self.model_fields_set & {
            "workflow_status",
            "assignee_user_id",
            "add_tags",
            "remove_tags",
            "internal_note",
        }:
            raise ValueError("Provide an operation")
        if self.model_fields_set & {"workflow_status", "internal_note"} and any(
            getattr(self, k) is None
            for k in self.model_fields_set & {"workflow_status", "internal_note"}
        ):
            raise ValueError("Status and note cannot be null")
        if set(self.add_tags) & set(self.remove_tags):
            raise ValueError("Tags cannot be added and removed together")
        return self


@router.post("/clips/bulk")
async def bulk_update_clips(
    payload: BulkUpdate, org: OrganizationAccess = Depends(active_organization)
):
    async with db.get_pool().acquire() as conn, conn.transaction():
        rows = await conn.fetch(
            """
            select c.* from public.clips c join public.jobs j on j.id=c.job_id
            join public.campaigns p on p.id=j.campaign_id where p.org_id=$1 and
            c.id=any($2::uuid[])
            and j.status='completed' order by c.id for update of c
            """,
            org.org_id,
            payload.clip_ids,
        )
        if len(rows) != len(payload.clip_ids):
            fail("clip_not_found", "One or more clips were not found.")
        if payload.assignee_user_id and not await conn.fetchval(
            "select 1 from public.organization_members where org_id=$1 and user_id=$2",
            org.org_id,
            payload.assignee_user_id,
        ):
            fail("member_not_found", "Member not found.")
        require_role(org, "editor")
        updates, events = [], []
        for row in rows:
            new = payload.workflow_status or row["workflow_status"]
            if not can_transition(row["workflow_status"], new):
                fail("invalid_transition", f"Cannot move {row['workflow_status']} to {new}.", 409)
            tags = sorted((set(row["tags"]) | set(payload.add_tags)) - set(payload.remove_tags))
            if len(tags) > 50:
                fail("too_many_tags", "A clip supports at most 50 tags.", 422)
            assignee = (
                payload.assignee_user_id
                if "assignee_user_id" in payload.model_fields_set
                else row["assignee_user_id"]
            )
            note = (
                payload.internal_note
                if "internal_note" in payload.model_fields_set
                else row["internal_note"]
            )
            details = {
                "assignee_user_id": str(assignee) if assignee else None,
                "tags": tags,
                "note_changed": note != row["internal_note"],
            }
            updates.append((row["id"], new, assignee, tags, note))
            events.append(
                (
                    row["id"],
                    row["workflow_status"],
                    new,
                    org.user_id,
                    payload.reason,
                    json.dumps(details),
                )
            )
        # Sent as two batches: one round trip per clip kept 200 clips locked for seconds.
        await conn.executemany(
            """
            update public.clips set workflow_status=$2,assignee_user_id=$3,tags=$4,
            internal_note=$5 where id=$1
            """,
            updates,
        )
        await conn.executemany(
            """
            insert into public.clip_status_events(clip_id,old_status,new_status,
            author_user_id,reason,details)
            values($1,$2,$3,$4,$5,$6::jsonb)
            """,
            events,
        )
    return {"updated": len(rows)}


@router.get("/clips/{clip_id}/history")
async def clip_history(clip_id: UUID, org: OrganizationAccess = Depends(active_organization)):
    async with db.get_pool().acquire() as conn:
        found = await conn.fetchval(
            """
            select c.id from public.clips c join public.jobs j on j.id=c.job_id
            join public.campaigns p on p.id=j.campaign_id where c.id=$1 and p.org_id=$2 and
            j.status='completed'
            """,
            clip_id,
            org.org_id,
        )
        if not found:
            fail("clip_not_found", "Clip not found.")
        rows = await conn.fetch(
            "select * from public.clip_status_events where clip_id=$1 order by created_at,id",
            clip_id,
        )
        return [{**dict(r), "details": json.loads(r["details"])} for r in rows]
