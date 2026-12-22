from __future__ import annotations

import secrets
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import AwareDatetime, Field, model_validator

from .. import db
from ..rate_limit import limiter
from ..services import storage
from ..settings import get_settings
from .access import OrganizationAccess, active_organization, fail, require_role
from .catalog import document, owned_row
from .export_files import ascii_name
from .organizations import token_hash
from .schemas import Payload
from .settings import get_agency_settings
from .trial import trial_locked

router = APIRouter(tags=["client review"])

# What a link gives access to. Listing, playing and deciding must agree on it.
LINK_CLIPS = """public.clips c join public.jobs j on j.id=c.job_id
    where j.campaign_id=$1 and ($2::uuid is null or j.id=$2) and j.status='completed'
    and c.workflow_status<>'rejected'"""


def link_key(request: Request) -> str:
    """Rate limits are counted per link, not per address.

    Visitors come through the site's rewrite, so the API sees the addresses of the
    hosting provider: every client shares them and they change from call to call.
    Tokens are 256 random bits, so guessing them is not what a limit has to stop.
    """
    return token_hash(request.path_params["token"])


class ReviewLinkCreate(Payload):
    scope: Literal["campaign", "job"] = "campaign"
    campaign_id: UUID | None = None
    job_id: UUID | None = None
    expires_at: AwareDatetime | None = None
    allow_download: bool = False

    @model_validator(mode="after")
    def target(self):
        if self.scope == "campaign" and (not self.campaign_id or self.job_id):
            raise ValueError("Campaign scope needs only campaign_id")
        if self.scope == "job" and not self.job_id:
            raise ValueError("Job scope needs job_id")
        if self.expires_at and self.expires_at <= datetime.now(UTC):
            raise ValueError("Expiration must be in the future")
        return self


class ReviewDecision(Payload):
    reviewer_name: str = Field(min_length=1, max_length=100)
    status: Literal["approved", "changes"]
    comment: str = Field(default="", max_length=2000)

    @model_validator(mode="after")
    def reason(self):
        if self.status == "changes" and not self.comment:
            raise ValueError("Explain the requested changes")
        return self


@router.post("/review-links", status_code=201)
async def create_review_link(
    payload: ReviewLinkCreate, org: OrganizationAccess = Depends(active_organization)
):
    async with db.get_pool().acquire() as conn:
        campaign_id = payload.campaign_id
        if payload.scope == "job":
            job = await conn.fetchrow(
                """
                select j.campaign_id from public.jobs j join public.campaigns p on
                p.id=j.campaign_id
                where j.id=$1 and p.org_id=$2
                """,
                payload.job_id,
                org.org_id,
            )
            if not job or (campaign_id and campaign_id != job["campaign_id"]):
                fail("job_not_found", "Job not found.")
            campaign_id = job["campaign_id"]
        await owned_row(conn, "campaigns", campaign_id, org.org_id)
        require_role(org, "editor")
        expires = payload.expires_at or datetime.now(UTC) + timedelta(
            days=get_agency_settings().review_days
        )
        if expires > datetime.now(UTC) + timedelta(days=get_agency_settings().review_max_days):
            fail("invalid_expiration", "Expiration exceeds the configured maximum.", 422)
        token = secrets.token_urlsafe(32)
        row = await conn.fetchrow(
            """
            insert into public.review_links(org_id,scope,campaign_id,job_id,token_hash,
            expires_at,allow_download,created_by)
            values($1,$2,$3,$4,$5,$6,$7,$8) returning id,scope,campaign_id,job_id,expires_at,
            allow_download,created_at
            """,
            org.org_id,
            payload.scope,
            campaign_id,
            payload.job_id,
            token_hash(token),
            expires,
            payload.allow_download,
            org.user_id,
        )
        return {
            **dict(row),
            "token": token,
            "review_url": f"{get_settings().web_base_url.rstrip('/')}/r/{token}",
        }


@router.get("/review-links")
async def list_review_links(
    campaign_id: UUID, org: OrganizationAccess = Depends(active_organization)
):
    async with db.get_pool().acquire() as conn:
        await owned_row(conn, "campaigns", campaign_id, org.org_id)
        links = await conn.fetch(
            """
            select id,scope,campaign_id,job_id,expires_at,revoked_at,allow_download,created_at
            from public.review_links where org_id=$1 and campaign_id=$2 order by created_at,id
            """,
            org.org_id,
            campaign_id,
        )
        decisions = await conn.fetch(
            """
            select r.* from public.clip_reviews r join public.review_links l on
            l.id=r.review_link_id
            where l.org_id=$1 and l.campaign_id=$2 order by r.created_at,r.id
            """,
            org.org_id,
            campaign_id,
        )
        return {"links": [dict(r) for r in links], "decisions": [dict(r) for r in decisions]}


@router.delete("/review-links/{link_id}", status_code=204)
async def revoke_review_link(link_id: UUID, org: OrganizationAccess = Depends(active_organization)):
    async with db.get_pool().acquire() as conn, conn.transaction():
        await owned_row(conn, "review_links", link_id, org.org_id)
        require_role(org, "editor")
        await conn.execute(
            """
            update public.review_links set revoked_at=coalesce(revoked_at,now()) where id=$1 and
            org_id=$2
            """,
            link_id,
            org.org_id,
        )
    return Response(status_code=204)


async def _public_link(conn, token, lock=False):
    if len(token) > 128:
        fail("review_not_found", "Review link not found or unavailable.")
    row = await conn.fetchrow(
        """select l.*,p.name as campaign_name from public.review_links l
        join public.campaigns p on p.id=l.campaign_id and p.org_id=l.org_id
        where l.token_hash=$1 and l.revoked_at is null and l.expires_at>now()"""
        + (" for update of l" if lock else ""),
        token_hash(token),
    )
    if row is None:
        fail("review_not_found", "Review link not found or unavailable.")
    return row


@router.get("/public/review/{token}")
@limiter.shared_limit(
    lambda: get_agency_settings().public_read_limit,
    scope="agency-public-review-read",
    key_func=link_key,
)
async def public_review(
    request: Request,
    token: str,
    after: UUID | None = None,
    limit: int = Query(default=50, ge=1, le=50),
):
    async with db.get_pool().acquire() as conn:
        link = await _public_link(conn, token)
        rows = await conn.fetch(
            f"""
            select c.id,c.title,c.hook_text,c.rationale,c.score_total,c.score_breakdown,
            coalesce(c.rendered_duration_seconds,c.duration_seconds) as duration_seconds
            from {LINK_CLIPS} and ($3::uuid is null or c.id>$3) order by c.id limit $4
            """,
            link["campaign_id"],
            link["job_id"],
            after,
            limit + 1,
        )
        locked = await trial_locked(conn, [row["id"] for row in rows])
    more = len(rows) > limit
    rows = rows[:limit]
    settings = get_settings()
    base = (settings.media_base_url or settings.api_base_url).rstrip("/")
    clips = []
    for row in rows:
        url = f"{base}/public/review/{token}/clips/{row['id']}/video"
        downloadable = link["allow_download"] and row["id"] not in locked
        clips.append(
            {
                **document(row),
                "preview_url": url,
                "download_url": f"{url}?download=1" if downloadable else None,
            }
        )
    return {
        "campaign_name": link["campaign_name"],
        "allow_download": link["allow_download"],
        "expires_in_seconds": int((link["expires_at"] - datetime.now(UTC)).total_seconds()),
        "clips": clips,
        "next_after": rows[-1]["id"] if more else None,
    }


@router.get("/public/review/{token}/clips/{clip_id}/video")
async def review_video(token: str, clip_id: UUID, download: bool = False):
    """Play a clip, or save it when the link allows it.

    The link is checked on every request, so revoking it also stops the videos. The
    storage key stays on the server: it contains the ids of the account and the job.
    """
    async with db.get_pool().acquire() as conn:
        link = await _public_link(conn, token)
        clip = await conn.fetchrow(
            f"select c.r2_key,c.title from {LINK_CLIPS} and c.id=$3",
            link["campaign_id"],
            link["job_id"],
            clip_id,
        )
        locked = await trial_locked(conn, [clip_id]) if download else set()
    if clip is None:
        fail("clip_not_found", "Clip not found.")
    if download and (not link["allow_download"] or locked):
        fail("download_not_allowed", "This link does not allow downloads.", 403)
    if get_settings().storage_backend != "local":
        return RedirectResponse(storage.presigned_get_url(clip["r2_key"], expires_in=300))
    path = storage.local_file(clip["r2_key"])
    if not path.is_file():
        fail("clip_not_found", "Clip not found.")
    name = f"{ascii_name(link['campaign_name'])}_{ascii_name(clip['title'] or 'clip')}.mp4"
    return FileResponse(
        path,
        media_type="video/mp4",
        filename=name if download else None,
        headers={"Cache-Control": "private, max-age=600"},
    )


@router.post("/public/review/{token}/clips/{clip_id}", status_code=201)
@limiter.shared_limit(
    lambda: get_agency_settings().public_write_limit,
    scope="agency-public-review-write",
    key_func=link_key,
)
async def submit_review(request: Request, token: str, clip_id: UUID, payload: ReviewDecision):
    async with db.get_pool().acquire() as conn, conn.transaction():
        link = await _public_link(conn, token, lock=True)
        clip = await conn.fetchval(
            f"select c.id from {LINK_CLIPS} and c.id=$3",
            link["campaign_id"],
            link["job_id"],
            clip_id,
        )
        if clip is None:
            fail("clip_not_found", "Clip not found.")
        row = await conn.fetchrow(
            """
            insert into public.clip_reviews(review_link_id,clip_id,reviewer_name,status,comment)
            values($1,$2,$3,$4,$5) returning id,clip_id,reviewer_name,status,comment,created_at
            """,
            link["id"],
            clip_id,
            payload.reviewer_name,
            payload.status,
            payload.comment,
        )
        return dict(row)
