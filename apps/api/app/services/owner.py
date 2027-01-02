"""What the person who runs ClipFactory looks at: who waits for them, where people stop, the money.

Administrators are left out of everything that counts customers. What the machines cost is counted
whole, their own videos included: it is paid all the same.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

import asyncpg

# The button of a plan, before payments open, sends this sentence as a report (ws.billing.wish in
# the two languages of the app). It is not a problem: it is somebody who wants to pay.
WISH = r"^(Préviens-moi quand|Tell me when) [^.]{1,40} (ouvre|opens)\.$"

# How far somebody went, from their own rows. A person is at the last thing they did.
STEPS = ("signed", "sent", "received", "kept", "paying")
_PEOPLE = """
    with people as (
      select p.user_id, p.email, p.trade, p.created_at as joined_at,
             p.created_at > now() - interval '7 days' as new,
             greatest(p.here_at, (select max(e.created_at) from analytics_events e
                                   where e.user_id = p.user_id and e.source = 'web')) as here_at,
             coalesce((select sum(l.delta) from credit_ledger l
                        where l.user_id = p.user_id), 0)::int as clips_left,
             paid.plan, paid.status::text as paid_status, paid.cancel_at_period_end as ending,
             coalesce(paid.price_eur_cents, 0) as price_cents,
             made.videos, got.clips,
             case when got.kept or exists (
                         select 1 from analytics_events e
                          where e.user_id = p.user_id and e.event_name = 'clip_download')
                       then 'kept' when got.clips > 0 then 'received'
                  when made.videos > 0 then 'sent' else 'signed' end as step,
             exists (select 1 from problem_reports r
                      where r.user_id = p.user_id and r.message ~ $1) as wants_plan
        from profiles p
        left join lateral (
          select d.name as plan, s.status, s.cancel_at_period_end, d.price_eur_cents
            from subscriptions s join plan_definitions d on d.code = s.plan_code
           where s.user_id = p.user_id and s.status in ('active', 'trialing', 'past_due')
           order by s.current_period_end desc nulls last limit 1) paid on true
        cross join lateral (
          select count(*)::int as videos from jobs j where j.user_id = p.user_id) made
        cross join lateral (
          select count(*)::int as clips,
                 coalesce(bool_or((c.chosen_version is not null or f.kind = 'good')
                                  and f.kind is distinct from 'bad'), false) as kept
            from clips c left join campaign_feedback f on f.clip_id = c.id
           where c.user_id = p.user_id) got
       where not p.is_admin)
"""
_PATH = _PEOPLE + """
    select count(*)::int as signed,
           count(*) filter (where step <> 'signed')::int as sent,
           count(*) filter (where step in ('received', 'kept'))::int as received,
           count(*) filter (where step = 'kept')::int as kept,
           count(*) filter (where paid_status = 'active')::int as paying,
           count(*) filter (where step = 'signed')::int as signed_stop,
           count(*) filter (where step = 'sent')::int as sent_stop,
           count(*) filter (where step = 'received')::int as received_stop,
           count(*) filter (where step = 'kept' and paid_status is null)::int as kept_stop,
           0 as paying_stop,
           count(*) filter (where new)::int as signed_new,
           count(*) filter (where wants_plan and paid_status is null)::int as wanting,
           count(*) filter (where paid_status = 'past_due')::int as unpaid,
           count(*) filter (where paid_status = 'active' and ending)::int as ending,
           coalesce(sum(price_cents) filter (where paid_status = 'active'), 0)::int as monthly_cents
      from people
"""
# Everybody, or the people behind one number of the page, by the condition that counts it.
_LIST = _PEOPLE + """
    select user_id::text as id, email, trade, joined_at, here_at, clips_left, plan,
           paid_status, ending, videos, clips, step, wants_plan
      from people
     where $2::text is null
        or (step = $2 and (step <> 'kept' or paid_status is null))
        or ($2 = 'wanting' and wants_plan and paid_status is null)
        or ($2 = 'unpaid' and paid_status = 'past_due')
        or ($2 = 'ending' and paid_status = 'active' and ending)
     order by joined_at desc, user_id limit $3
"""
_MONTH = "(date_trunc('month', now() at time zone 'Europe/Paris') at time zone 'Europe/Paris')"
_BEFORE = (
    "(date_trunc('month', now() at time zone 'Europe/Paris') - interval '1 month')"
    " at time zone 'Europe/Paris'"
)
_COSTS = f"""
    select (select coalesce(sum(total_cost_estimate_cents), 0)
              from jobs where queued_at >= {_MONTH})
         + (select coalesce(sum(cost_usd) * 100, 0)
              from prospect_letters where asked_at >= {_MONTH}) as cents,
           (select count(*) from clips where created_at >= {_MONTH})::int as clips,
           (select count(*) from clips
             where created_at >= {_BEFORE} and created_at < {_MONTH})::int as clips_before
"""
_VIDEOS = """
    select j.id::text, j.source_url, j.source_title, j.source_channel, p.email, j.status::text,
           j.current_step, j.error_code, j.error_message, j.queued_at, j.finished_at,
           j.total_cost_estimate_cents as cost_cents,
           (select count(*) from clips c where c.job_id = j.id)::int as clips
      from jobs j join profiles p on p.user_id = j.user_id
     where not p.is_admin
     order by j.queued_at desc, j.id limit $1
"""
# The last video of these people failed, in the last two weeks: they left with nothing.
_LEFT_EMPTY = """
    select * from (
      select distinct on (j.user_id) j.id::text, j.source_url, j.source_title, p.email,
             j.status::text, j.error_code, j.error_message, j.queued_at
        from jobs j join profiles p on p.user_id = j.user_id
       where not p.is_admin
       order by j.user_id, j.queued_at desc) last
     where status = 'failed' and queued_at > now() - interval '14 days'
       and not exists (select 1 from analytics_events e join profiles o on o.user_id = e.user_id
                        where e.event_name = $1 and e.properties ->> 'job_id' = last.id
                          and o.is_admin)
     order by queued_at desc limit 50
"""
# An administrator has dealt with a video that failed. The same event from a customer says nothing.
SETTLED = "failed_video_settled"
_REPORTS = """
    select r.id, r.message, r.page, r.status, r.created_at, p.email
      from problem_reports r join profiles p on p.user_id = r.user_id
     where r.status in ('new', 'working') and r.message !~ $1
     order by r.created_at, r.id limit 100
"""
# Videos are made one after the other. One that waits while none is being made, or one that takes
# hours, says that the machine has stopped.
_STUCK = """
    with open as (
      select status::text as status, queued_at, coalesce(started_at, queued_at) as since
        from jobs
       where status in ('queued', 'downloading', 'transcribing', 'analyzing', 'rendering'))
    select count(*)::int as videos, min(since) as since from open
     where (status <> 'queued' and since < now() - interval '2 hours')
        or (status = 'queued' and queued_at < now() - interval '30 minutes'
            and not exists (select 1 from open where status <> 'queued'))
"""


async def look(
    conn: asyncpg.Connection, *, among: str | None, people: int, videos: int
) -> dict[str, Any]:
    async with conn.transaction(isolation="repeatable_read", readonly=True):
        path = await conn.fetchrow(_PATH, WISH)
        costs = await conn.fetchrow(_COSTS)
        stuck = await conn.fetchrow(_STUCK)
        return {
            "path": [
                {"step": step, "people": path[step], "stopped": path[f"{step}_stop"]}
                for step in STEPS
            ],
            "signed_new": path["signed_new"],
            "money": {
                "monthly_cents": path["monthly_cents"],
                "wanting": path["wanting"],
                "unpaid": path["unpaid"],
                "ending": path["ending"],
                "ai_cents": float(costs["cents"]),
                "clips": costs["clips"],
                "clips_before": costs["clips_before"],
            },
            "stuck": dict(stuck) if stuck["videos"] else None,
            "reports": [dict(row) for row in await conn.fetch(_REPORTS, WISH)],
            "left_empty": [dict(row) for row in await conn.fetch(_LEFT_EMPTY, SETTLED)],
            "people": [dict(row) for row in await conn.fetch(_LIST, WISH, None, people)],
            "among": among and [dict(row) for row in await conn.fetch(_LIST, WISH, among, people)],
            "videos": [dict(row) for row in await conn.fetch(_VIDEOS, videos)],
        }


async def file_report(conn: asyncpg.Connection, report: int, status: str) -> bool:
    return bool(await conn.fetchval(
        "update problem_reports set status = $2 where id = $1 returning id", report, status))


async def settle_video(
    conn: asyncpg.Connection, owner: str, job: UUID, settled: bool
) -> bool:
    async with conn.transaction():
        if not await conn.fetchval("select 1 from jobs where id = $1 for update", job):
            return False
        await conn.execute(
            """delete from analytics_events
                where event_name = $1 and properties ->> 'job_id' = $2""", SETTLED, str(job))
        if settled:
            await conn.execute(
                """insert into analytics_events (user_id, event_name, source, properties)
                   values ($1, $2, 'api', jsonb_build_object('job_id', $3::text))""",
                owner, SETTLED, str(job))
    return True
