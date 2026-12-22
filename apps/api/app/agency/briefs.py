from __future__ import annotations

import json
from dataclasses import asdict
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import Field

from .. import db
from .access import OrganizationAccess, active_organization, fail, require_role
from .catalog import document, owned_row
from .compliance import BriefRules, check_clip_compliance, publication_text
from .schemas import Payload

router = APIRouter(tags=["campaign briefs"])


class BriefWrite(Payload):
    rules: BriefRules
    expected_version: int | None = Field(default=None, ge=0, strict=True)


async def campaign_context(conn, campaign_ids, org_id):
    rows = await conn.fetch(
        """
        with counts as (
        select j.campaign_id,count(*)::integer as clip_count,
        count(*) filter(where c.workflow_status<>'rejected')::integer as clips_kept
        from public.clips c
        join public.jobs j on j.id=c.job_id where j.campaign_id=any($1::uuid[]) and
        j.status='completed' group by j.campaign_id
        ), latest as (
        select distinct on (campaign_id) campaign_id,rules,version from public.campaign_briefs
        where campaign_id=any($1::uuid[]) and org_id=$2 order by campaign_id,version desc
        ) select p.id,coalesce(c.clip_count,0) as clip_count,coalesce(c.clips_kept,0) as
        clips_kept,b.rules,b.version from public.campaigns p
        left join counts c on c.campaign_id=p.id left join latest b on b.campaign_id=p.id
        where p.id=any($1::uuid[]) and p.org_id=$2
        """,
        list(campaign_ids),
        org_id,
    )
    return {
        r["id"]: {
            "clip_count": r["clip_count"],
            "clips_kept": r["clips_kept"],
            "version": r["version"] or 0,
            "rules": BriefRules.model_validate_json(r["rules"]) if r["rules"] else BriefRules(),
        }
        for r in rows
    }


def evaluate_row(row, context):
    clip = document(row)
    return {
        **asdict(check_clip_compliance(clip, context["rules"])),
        "publication_text": publication_text(clip, context["rules"]),
    }


@router.get("/campaigns/{campaign_id}/brief")
async def get_brief(campaign_id: UUID, org: OrganizationAccess = Depends(active_organization)):
    async with db.get_pool().acquire() as conn:
        await owned_row(conn, "campaigns", campaign_id, org.org_id)
        row = await conn.fetchrow(
            """
            select * from public.campaign_briefs where campaign_id=$1 and org_id=$2 order by
            version desc limit 1
            """,
            campaign_id,
            org.org_id,
        )
        return (
            {**dict(row), "rules": json.loads(row["rules"])}
            if row
            else {"campaign_id": campaign_id, "version": 0, "rules": None}
        )


@router.put("/campaigns/{campaign_id}/brief")
async def put_brief(
    campaign_id: UUID, payload: BriefWrite, org: OrganizationAccess = Depends(active_organization)
):
    async with db.get_pool().acquire() as conn, conn.transaction():
        await conn.fetchval(
            "select id from public.campaigns where id=$1 and org_id=$2 for update",
            campaign_id,
            org.org_id,
        )
        await owned_row(conn, "campaigns", campaign_id, org.org_id)
        require_role(org, "editor")
        version = await conn.fetchval(
            """
            select coalesce(max(version),0) from public.campaign_briefs where campaign_id=$1 and
            org_id=$2
            """,
            campaign_id,
            org.org_id,
        )
        if payload.expected_version is not None and payload.expected_version != version:
            fail("brief_version_conflict", "The brief has changed. Reload before saving.", 409)
        row = await conn.fetchrow(
            """insert into public.campaign_briefs(org_id,campaign_id,version,rules,created_by)
            values($1,$2,$3,$4::jsonb,$5) returning *""",
            org.org_id,
            campaign_id,
            version + 1,
            payload.rules.model_dump_json(),
            org.user_id,
        )
        return {**dict(row), "rules": json.loads(row["rules"])}


@router.get("/clips/{clip_id}/compliance")
async def get_clip_compliance(
    clip_id: UUID, org: OrganizationAccess = Depends(active_organization)
):
    async with db.get_pool().acquire() as conn:
        row = await conn.fetchrow(
            """
            select c.*,p.id as campaign_id from public.clips c join public.jobs j on
            j.id=c.job_id
            join public.campaigns p on p.id=j.campaign_id where c.id=$1 and p.org_id=$2 and
            j.status='completed'
            """,
            clip_id,
            org.org_id,
        )
        if row is None:
            fail("clip_not_found", "Clip not found.")
        context = (await campaign_context(conn, [row["campaign_id"]], org.org_id))[
            row["campaign_id"]
        ]
        return {
            "clip_id": clip_id,
            "brief_version": context["version"],
            **evaluate_row(row, context),
        }
