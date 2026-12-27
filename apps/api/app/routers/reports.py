"""A customer says that something is wrong. It is kept for us, and no route reads it back:
ops/reports.py does, on the machine that runs the service."""

import json

from fastapi import APIRouter, Depends, HTTPException, Request, status

from ..auth import CurrentUser, current_user
from ..db import get_pool
from ..rate_limit import LIMIT_REPORTS_CREATE, limiter
from ..schemas import ReportCreate, ReportReceived

router = APIRouter(tags=["reports"])

REPORTS_PER_DAY = 20  # of one account, over the last 24 hours
BROWSER_MAX = 300

# The clip and the video stay only when they belong to the account, and a clip brings its video.
_KEEP_SQL = """
    insert into problem_reports (user_id, clip_id, job_id, message, page, details)
    select $1::uuid, c.id, coalesce(c.job_id, j.id), $4, $5, $6::jsonb
      from (values (1)) report
      left join clips c on c.id = $2::uuid and c.user_id = $1::uuid
      left join jobs j on j.id = $3::uuid and j.user_id = $1::uuid
"""


@router.post("/reports", response_model=ReportReceived, status_code=status.HTTP_201_CREATED)
@limiter.limit(LIMIT_REPORTS_CREATE)
async def report_problem(
    request: Request, payload: ReportCreate, user: CurrentUser = Depends(current_user)
) -> ReportReceived:
    details = payload.seen.model_dump(exclude_none=True) if payload.seen else {}
    details["browser"] = request.headers.get("user-agent", "")[:BROWSER_MAX]
    async with get_pool().acquire() as conn, conn.transaction():
        # One at a time for an account, or two sent together would both be the last one.
        await conn.execute(
            "select pg_advisory_xact_lock(hashtext($1))", f"problem-reports:{user.user_id}"
        )
        sent = await conn.fetchval(
            """select count(*) from problem_reports
                where user_id = $1 and created_at > now() - interval '24 hours'""",
            user.user_id,
        )
        if sent >= REPORTS_PER_DAY:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail={
                    "code": "too_many_reports",
                    "message": f"{REPORTS_PER_DAY} reports a day at most. We are reading yours.",
                },
            )
        await conn.execute(
            _KEEP_SQL,
            user.user_id,
            payload.clip_id,
            payload.job_id,
            payload.message,
            payload.page,
            json.dumps(details),
        )
    return ReportReceived()
