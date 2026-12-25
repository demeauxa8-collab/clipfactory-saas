from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import stripe
import structlog
from fastapi import APIRouter, Depends, HTTPException, Request, status

from ..auth import CurrentUser, current_user
from ..db import get_pool
from ..rate_limit import (
    LIMIT_BILLING_CHECKOUT,
    LIMIT_BILLING_SYNC,
    LIMIT_STRIPE_WEBHOOK,
    limiter,
)
from ..schemas import BillingSyncResponse, CheckoutCreate, CheckoutResponse, PortalResponse
from ..services import analytics
from ..services import billing as billing_svc

log = structlog.get_logger()

router = APIRouter(tags=["billing"])


@contextmanager
def _http_errors(action: str) -> Iterator[None]:
    """A refusal of ours is a 422 with its code, a Stripe that fails or hangs a 502."""
    try:
        yield
    except billing_svc.BillingError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": exc.code, "message": exc.message},
        ) from exc
    except (stripe.StripeError, TimeoutError) as exc:
        log.error(f"billing.{action}.provider_failed", err=f"{type(exc).__name__}: {exc}")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={"code": "billing_provider_unavailable", "message": "Billing is unavailable."},
        ) from exc


@router.post("/billing/checkout", response_model=CheckoutResponse)
@limiter.limit(LIMIT_BILLING_CHECKOUT)
async def create_checkout(
    request: Request,
    payload: CheckoutCreate,
    user: CurrentUser = Depends(current_user),
) -> CheckoutResponse:
    pool = get_pool()
    with _http_errors("checkout"):
        async with billing_svc.stripe_connection(pool) as conn:
            url = await billing_svc.create_checkout_url(
                conn,
                user_id=user.user_id,
                email=user.email,
                plan_code=payload.plan_code,
                locale=payload.locale,
            )
    analytics.fire_and_forget(
        analytics.track_with_pool(
            pool,
            event_name="checkout_started",
            source="api",
            user_id=user.user_id,
            properties={"plan_code": payload.plan_code},
        )
    )
    return CheckoutResponse(checkout_url=url)


@router.post("/billing/sync", response_model=BillingSyncResponse)
@limiter.limit(LIMIT_BILLING_SYNC)
async def sync_billing(
    request: Request, user: CurrentUser = Depends(current_user)
) -> BillingSyncResponse:
    """The buyer is back from Stripe: apply what Stripe has, its webhook may be late."""
    with _http_errors("sync"):
        account = await billing_svc.sync_account(get_pool(), user_id=user.user_id)
    return BillingSyncResponse(active=account.active, changed=account.changed)


@router.post("/billing/portal", response_model=PortalResponse)
@limiter.limit(LIMIT_BILLING_CHECKOUT)
async def create_portal(
    request: Request, user: CurrentUser = Depends(current_user)
) -> PortalResponse:
    with _http_errors("portal"):
        async with billing_svc.stripe_connection(get_pool()) as conn:
            url = await billing_svc.create_portal_url(conn, user_id=user.user_id)
    return PortalResponse(portal_url=url)


@router.post("/stripe/webhook", include_in_schema=False)
@limiter.limit(LIMIT_STRIPE_WEBHOOK)
async def stripe_webhook(request: Request) -> dict[str, bool]:
    signature = request.headers.get("stripe-signature")
    if not signature:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="missing_stripe_signature"
        )
    payload = await request.body()

    try:
        event = billing_svc.construct_event(payload, signature)
    except (stripe.SignatureVerificationError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="invalid_signature"
        ) from exc

    try:
        outcome = await billing_svc.process_webhook_event(get_pool(), event)
    except billing_svc.WebhookRetry as exc:
        # Transient (Stripe or database unreachable): Stripe delivers it again.
        log.warning("stripe.webhook.retry", event_type=event["type"], err=str(exc))
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "billing_webhook_retry", "message": "Webhook processing will retry."},
        ) from exc
    if outcome == "duplicate":
        return {"received": True}

    analytics.fire_and_forget(
        analytics.track_with_pool(
            get_pool(),
            event_name="billing_webhook",
            source="api",
            properties={"type": event["type"], "outcome": outcome},
        )
    )
    return {"received": True}
