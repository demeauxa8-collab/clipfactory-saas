from fastapi import APIRouter, Depends, HTTPException, Request, status

from ..auth import CurrentUser, current_user
from ..db import get_pool
from ..rate_limit import LIMIT_FEEDBACK_CREATE, limiter
from ..schemas import Feedback, FeedbackCreate
from ..services import analytics

router = APIRouter(tags=["feedback"])


@router.post(
    "/clips/{clip_id}/feedback",
    response_model=Feedback,
    status_code=status.HTTP_201_CREATED,
)
@limiter.limit(LIMIT_FEEDBACK_CREATE)
async def post_clip_feedback(
    request: Request,
    clip_id: str,
    payload: FeedbackCreate,
    user: CurrentUser = Depends(current_user),
) -> Feedback:
    pool = get_pool()
    async with pool.acquire() as conn:
        clip_row = await conn.fetchrow(
            """
            select j.campaign_id, public.work_role($2, c.user_id, j.campaign_id) as role
              from clips c
              join jobs j on j.id = c.job_id
             where c.id = $1
            """,
            clip_id,
            user.user_id,
        )
        if clip_row is None or clip_row["role"] is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="clip_not_found")

        row = await conn.fetchrow(
            """
            insert into campaign_feedback (clip_id, user_id, campaign_id, kind, note)
            values ($1, $2, $3, $4, $5)
            on conflict (clip_id, user_id)
              do update set kind = excluded.kind, note = excluded.note, created_at = now()
            returning id, clip_id, kind, note, created_at
            """,
            clip_id,
            user.user_id,
            clip_row["campaign_id"],
            payload.kind,
            payload.note,
        )

    analytics.fire_and_forget(
        analytics.track_with_pool(
            pool,
            event_name="clip_feedback",
            source="api",
            user_id=user.user_id,
            properties={
                "clip_id": clip_id,
                "kind": payload.kind,
                "has_note": bool(payload.note),
            },
        )
    )

    return Feedback(
        id=str(row["id"]),
        clip_id=str(row["clip_id"]),
        kind=row["kind"],
        note=row["note"],
        created_at=row["created_at"],
    )
