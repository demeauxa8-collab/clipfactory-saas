from __future__ import annotations

import json
from dataclasses import asdict
from time import perf_counter
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, Query

from .. import db
from .access import OrganizationAccess, active_organization
from .briefs import campaign_context, evaluate_row
from .catalog import document, owned_row
from .compliance import BriefRules, check_clip_compliance
from .workflow import TRANSITIONS

router = APIRouter(tags=["campaign reporting"])
log = structlog.get_logger()

CREDITS_SQL = """select greatest(0,-coalesce(sum(l.delta) filter (
    where l.reason in ('job_debit','job_refund')),0))::bigint as credits_consumed
    from public.credit_ledger l join public.jobs j on j.id=l.job_id
    join public.campaigns p on p.id=j.campaign_id where p.id=$1 and p.org_id=$2"""

STATUS_SQL = """select c.workflow_status,count(*)::integer as count
    from public.clips c join public.jobs j on j.id=c.job_id
    join public.campaigns p on p.id=j.campaign_id
    where p.id=$1 and p.org_id=$2 and j.status='completed' group by c.workflow_status"""

DAILY_SQL = """
    with counts as (
    select (c.created_at at time zone 'UTC')::date as day,count(*)::integer as count
    from public.clips c join public.jobs j on j.id=c.job_id
    join public.campaigns p on p.id=j.campaign_id where p.id=$1 and p.org_id=$2
    and j.status='completed' and c.created_at>=(date_trunc('day',now() at time zone 'UTC') at
    time zone 'UTC')-interval '29 days'
    and c.created_at<(date_trunc('day',now() at time zone 'UTC') at time zone 'UTC')+interval
    '1 day'
    group by 1
    ) select calendar.day::date as day,coalesce(c.count,0) as count from generate_series(
    (now() at time zone 'UTC')::date-29,(now() at time zone 'UTC')::date,interval '1 day') as
    calendar(day)
    left join counts c on c.day=calendar.day::date order by calendar.day
"""

SOURCES_SQL = """
    select j.source_url,count(c.id)::integer as produced,
    count(c.id) filter(where c.workflow_status in ('approved','delivered','published'))::integer
    as approved,
    count(c.id) filter(where c.workflow_status='published')::integer as published
    from public.jobs j join public.campaigns p on p.id=j.campaign_id
    left join public.clips c on c.job_id=j.id and j.status='completed'
    where p.id=$1 and p.org_id=$2 group by j.source_url order by j.source_url
"""

ASSIGNEES_SQL = """
    select c.assignee_user_id,count(*)::integer as produced,
    count(*) filter(where c.workflow_status in ('approved','delivered','published'))::integer as
    approved,
    count(*) filter(where c.workflow_status='published')::integer as published
    from public.clips c join public.jobs j on j.id=c.job_id
    join public.campaigns p on p.id=j.campaign_id where p.id=$1 and p.org_id=$2 and
    j.status='completed'
    group by c.assignee_user_id order by c.assignee_user_id nulls first
"""

COMPLIANCE_SQL = """
    select b.rules,b.version,count(c.id)::integer as clip_count,
    coalesce(jsonb_agg(jsonb_build_object(
    'rendered_duration_seconds',c.rendered_duration_seconds,'duration_seconds',
    c.duration_seconds,
    'width',c.width,'height',c.height,'hook_text',c.hook_text,
    'transcript_excerpt',c.transcript_excerpt,'segments',c.segments
    )) filter(where c.id is not null),'[]'::jsonb) as clips
    from public.campaigns p
    left join lateral(select rules,version from public.campaign_briefs where campaign_id=p.id
    and org_id=p.org_id
    order by version desc limit 1) b on true
    left join public.jobs j on j.campaign_id=p.id and j.status='completed'
    left join public.clips c on c.job_id=j.id
    where p.id=$1 and p.org_id=$2 group by b.rules,b.version
"""

APPROVAL_SQL = """
    with approvals as (
    select c.id,c.created_at,min(e.created_at) filter(where e.new_status='approved'
    and e.old_status is distinct from e.new_status) as approved_at
    from public.clips c join public.jobs j on j.id=c.job_id
    join public.campaigns p on p.id=j.campaign_id
    left join public.clip_status_events e on e.clip_id=c.id
    where p.id=$1 and p.org_id=$2 and j.status='completed' group by c.id,c.created_at
    ) select avg(extract(epoch from (approved_at-created_at)))::float8 as mean_seconds,
    count(approved_at)::integer as sample_count from approvals where approved_at>=created_at
"""


def _compliance_totals(row):
    rules = BriefRules.model_validate_json(row["rules"]) if row["rules"] else BriefRules()
    totals = {"ok": 0, "ko": 0, "not_verifiable": 0}
    for clip in json.loads(row["clips"]):
        clip["campaign_clip_count"] = row["clip_count"]
        totals[check_clip_compliance(clip, rules).status] += 1
    denominator = sum(totals.values())
    return {
        "brief_version": row["version"] or 0,
        "counts": totals,
        "rates": {k: v / denominator if denominator else None for k, v in totals.items()},
    }


async def build_dashboard(conn, campaign_id: UUID, org_id: UUID):
    """One aggregate query per block, timing includes decoding and rule evaluation."""
    result = {}
    timings = {}
    for name, sql in (
        ("workflow_status", STATUS_SQL),
        ("produced_per_day", DAILY_SQL),
        ("sources", SOURCES_SQL),
        ("assignees", ASSIGNEES_SQL),
        ("compliance", COMPLIANCE_SQL),
        ("credits", CREDITS_SQL),
        ("approval_time", APPROVAL_SQL),
    ):
        started = perf_counter()
        rows = await conn.fetch(sql, campaign_id, org_id)
        if name == "workflow_status":
            value = dict.fromkeys(TRANSITIONS, 0)
            value.update({r["workflow_status"]: r["count"] for r in rows})
        elif name == "compliance":
            value = _compliance_totals(rows[0])
        elif name in {"credits", "approval_time"}:
            value = dict(rows[0])
        else:
            value = [dict(row) for row in rows]
        timings[name] = round((perf_counter() - started) * 1000, 3)
        result[name] = value
    return result, timings


@router.get("/campaigns/{campaign_id}/dashboard")
async def campaign_dashboard(
    campaign_id: UUID, org: OrganizationAccess = Depends(active_organization)
):
    async with (
        db.get_pool().acquire() as conn,
        conn.transaction(isolation="repeatable_read", readonly=True),
    ):
        await owned_row(conn, "campaigns", campaign_id, org.org_id)
        result, timings = await build_dashboard(conn, campaign_id, org.org_id)
    log.info("campaign.dashboard_measured", campaign_id=str(campaign_id), block_ms=timings)
    return {"campaign_id": campaign_id, **result}


@router.get("/campaigns/{campaign_id}/report")
async def campaign_report(
    campaign_id: UUID,
    after: UUID | None = None,
    limit: int = Query(default=200, ge=1, le=500),
    org: OrganizationAccess = Depends(active_organization),
):
    async with (
        db.get_pool().acquire() as conn,
        conn.transaction(isolation="repeatable_read", readonly=True),
    ):
        campaign = await owned_row(conn, "campaigns", campaign_id, org.org_id)
        contexts = await campaign_context(conn, [campaign_id], org.org_id)
        context = contexts[campaign_id]
        rows = await conn.fetch(
            """
            select c.id,c.job_id,c.title,c.hook_text,c.rationale,c.score_total,c.score_breakdown,
            
            c.rendered_duration_seconds,c.duration_seconds,c.width,c.height,c.segments,
            c.transcript_excerpt,
            c.workflow_status,c.created_at,j.source_url
            from public.clips c join public.jobs j on j.id=c.job_id join public.campaigns p on
            p.id=j.campaign_id
            where p.id=$1 and p.org_id=$2 and j.status='completed' and ($3::uuid is null or
            c.id>$3)
            order by c.id limit $4
            """,
            campaign_id,
            org.org_id,
            after,
            limit + 1,
        )
        more = len(rows) > limit
        rows = rows[:limit]
        decisions = await conn.fetch(
            """
            select r.id,r.clip_id,r.reviewer_name,r.status,r.comment,r.created_at
            from public.clip_reviews r join public.review_links l on l.id=r.review_link_id
            where l.campaign_id=$1 and l.org_id=$2 and r.clip_id=any($3::uuid[]) order by
            r.created_at,r.id
            """,
            campaign_id,
            org.org_id,
            [r["id"] for r in rows],
        )
        credits = await conn.fetchval(CREDITS_SQL, campaign_id, org.org_id)
    by_clip = {}
    for decision in decisions:
        by_clip.setdefault(decision["clip_id"], []).append(dict(decision))
    clips = []
    for row in rows:
        value = document(row)
        value["compliance"] = asdict(evaluate_row(row, context))
        value["reviews"] = by_clip.get(row["id"], [])
        clips.append(value)
    return {
        "campaign": {
            "id": campaign_id,
            "name": campaign["name"],
            "client_id": campaign["client_id"],
        },
        "brief_version": context["version"],
        "clips_total": context["clip_count"],
        "credits_consumed": credits,
        "clips": clips,
        "next_after": rows[-1]["id"] if more else None,
    }
