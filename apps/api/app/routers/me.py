import asyncpg
from fastapi import APIRouter, Depends, Request

from ..auth import CurrentUser, current_user
from ..db import get_pool
from ..rate_limit import LIMIT_CHANGES, limiter
from ..schemas import CreditBalance, MeResponse, Profile, SubscriptionInfo, ThemeSaved, ThemeUpdate
from ..services import analytics
from ..services import credits as credits_svc

router = APIRouter(tags=["me"])


@router.get("/me", response_model=MeResponse)
async def me(user: CurrentUser = Depends(current_user)) -> MeResponse:
    pool = get_pool()
    async with pool.acquire() as conn:
        profile_row = await conn.fetchrow(
            "select user_id, email, full_name from profiles where user_id = $1",
            user.user_id,
        )
        if profile_row is None:
            # Trigger should have created it. If we are here, create defensively.
            profile_row = await conn.fetchrow(
                """
                insert into profiles (user_id, email)
                values ($1, $2)
                on conflict (user_id) do update set email = excluded.email
                returning user_id, email, full_name
                """,
                user.user_id,
                user.email or "",
            )

        sub_row = await conn.fetchrow(
            """
            select plan_code, status, current_period_end, cancel_at_period_end
              from subscriptions
             where user_id = $1 and status in ('trialing', 'active', 'past_due')
             order by current_period_end desc nulls last
             limit 1
            """,
            user.user_id,
        )

        balance = await credits_svc.get_balance(conn, user.user_id)

    return MeResponse(
        profile=Profile(
            user_id=str(profile_row["user_id"]),
            email=profile_row["email"],
            full_name=profile_row["full_name"],
        ),
        subscription=(
            SubscriptionInfo(
                plan_code=sub_row["plan_code"],
                status=sub_row["status"],
                current_period_end=sub_row["current_period_end"],
                cancel_at_period_end=sub_row["cancel_at_period_end"],
            )
            if sub_row
            else None
        ),
        credits=CreditBalance(balance=balance),
    )


@router.put("/me/theme", response_model=ThemeSaved)
@limiter.limit(LIMIT_CHANGES)
async def set_theme(
    request: Request, payload: ThemeUpdate, user: CurrentUser = Depends(current_user)
) -> ThemeSaved:
    """Remember the caller's theme, and nothing else of the profile.

    ``shown`` marks the question as asked: it never replaces a choice.
    """
    shown = payload.source == "shown"
    pool = get_pool()
    async with pool.acquire() as conn:
        try:
            await conn.execute(
                """
                update profiles set app_theme = $2
                 where user_id = $1 and (app_theme is null or not $3)
                """,
                user.user_id,
                payload.theme,
                shown,
            )
            saved = True
        except asyncpg.UndefinedColumnError:
            # Deployed ahead of its migration: the browser keeps the choice.
            saved = False
    analytics.fire_and_forget(
        analytics.track_with_pool(
            pool,
            event_name="app_theme_shown" if shown else "app_theme_chosen",
            source="api",
            user_id=user.user_id,
            properties={"theme": payload.theme, "from": payload.source},
        )
    )
    return ThemeSaved(saved=saved)
