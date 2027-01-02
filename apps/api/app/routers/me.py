from contextlib import suppress

import asyncpg
from fastapi import APIRouter, Depends, Request, status

from ..auth import CurrentUser, current_user
from ..db import get_pool
from ..rate_limit import LIMIT_CHANGES, limiter
from ..schemas import (
    CreditBalance,
    Here,
    Letters,
    MeResponse,
    Profile,
    SubscriptionInfo,
    ThemeSaved,
    ThemeUpdate,
    TradeUpdate,
)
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


@router.put("/me/trade", response_model=TradeUpdate)
@limiter.limit(LIMIT_CHANGES)
async def set_trade(
    request: Request, payload: TradeUpdate, user: CurrentUser = Depends(current_user)
) -> TradeUpdate:
    """What the caller does: it only orders what the app shows. Answers what is kept."""
    pool = get_pool()
    async with pool.acquire() as conn:
        kept = await conn.fetchval(
            """
            update profiles set trade = case when $2 = 'unsaid' then coalesce(trade, $2) else $2 end
             where user_id = $1
            returning trade
            """,
            user.user_id,
            payload.trade,
        )
    analytics.fire_and_forget(
        analytics.track_with_pool(
            pool,
            event_name="trade_said",
            source="api",
            user_id=user.user_id,
            properties={"trade": payload.trade},
        )
    )
    return TradeUpdate(trade=kept)


@router.put("/me/here", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit(LIMIT_CHANGES)
async def set_here(
    request: Request, payload: Here, user: CurrentUser = Depends(current_user)
) -> None:
    """Their space is in front of them: the worker writes to those who left (letters.py)."""
    async with get_pool().acquire() as conn:
        # Deployed ahead of its migration: nobody is written to yet.
        with suppress(asyncpg.UndefinedColumnError):
            await conn.execute(
                "update profiles set here_at = now(), language = $2 where user_id = $1",
                user.user_id,
                payload.language,
            )


@router.put("/me/letters", response_model=Letters)
@limiter.limit(LIMIT_CHANGES)
async def set_letters(
    request: Request, payload: Letters, user: CurrentUser = Depends(current_user)
) -> Letters:
    """Whether they want the e-mail that says a video is over."""
    async with get_pool().acquire() as conn:
        await conn.execute(
            "update profiles set letters = $2 where user_id = $1", user.user_id, payload.wanted
        )
    return payload
