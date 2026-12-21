from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import asyncpg
import stripe
import structlog

from ..settings import get_settings
from . import credits as credits_svc

log = structlog.get_logger()

# Every Stripe call and the webhook endpoint (ops/stripe/bootstrap.py) use this
# version, so payloads always have the shape the handlers below read.
STRIPE_API_VERSION = "2025-04-30.basil"

# Sentence next to the terms checkbox in Checkout, in the language of the app,
# linking to the terms of sale in that language (path on the web site).
# L221-28 13° Code de la consommation: for a digital service supplied at once,
# the buyer asks for immediate access and waives the right of withdrawal.
_TERMS_ACCEPTANCE = {
    "fr": (
        "/cgv",
        "J'accepte les [CGV]({url}). Je demande l'accès immédiat au service et je "
        "reconnais perdre mon droit de rétractation dès son exécution.",
    ),
    "en": (
        "/en/legal/sales",
        "I accept the [terms of sale]({url}). I ask for immediate access to the service "
        "and acknowledge that I lose my right of withdrawal once it starts.",
    ),
}


def _terms_acceptance(locale: str) -> str:
    path, sentence = _TERMS_ACCEPTANCE.get(locale, _TERMS_ACCEPTANCE["fr"])
    return sentence.format(url=f"{get_settings().web_base_url}{path}")


class BillingError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _ensure_stripe_configured() -> None:
    settings = get_settings()
    if not settings.stripe_secret_key:
        raise BillingError("billing_unavailable", "Billing is not configured yet.")
    stripe.api_key = settings.stripe_secret_key
    stripe.api_version = STRIPE_API_VERSION


async def _get_or_create_customer(
    conn: asyncpg.Connection, *, user_id: str, email: str | None
) -> str:
    """Ensures the user has a Stripe customer id; returns it."""
    _ensure_stripe_configured()
    row = await conn.fetchrow(
        "select stripe_customer_id from profiles where user_id = $1",
        user_id,
    )
    if row and row["stripe_customer_id"]:
        return str(row["stripe_customer_id"])

    customer = stripe.Customer.create(
        email=email,
        metadata={"user_id": user_id},
    )
    await conn.execute(
        "update profiles set stripe_customer_id = $1 where user_id = $2",
        customer.id,
        user_id,
    )
    return str(customer.id)


async def create_checkout_url(
    conn: asyncpg.Connection,
    *,
    user_id: str,
    email: str | None,
    plan_code: str,
    locale: str = "fr",
) -> str:
    settings = get_settings()
    _ensure_stripe_configured()
    plan_row = await conn.fetchrow(
        "select stripe_price_id from plan_definitions where code = $1 and is_active",
        plan_code,
    )
    if plan_row is None:
        raise BillingError("plan_unavailable", "This plan is not available for checkout yet.")
    price_id = plan_row["stripe_price_id"]
    if not price_id and plan_code == "starter":
        price_id = settings.stripe_starter_price_id
    if not price_id:
        raise BillingError("plan_unavailable", "This plan is not available for checkout yet.")

    # Only a live Stripe subscription blocks a second checkout. The free trial
    # is not one (it has no subscription row), so trial accounts can buy.
    existing = await conn.fetchrow(
        """
        select plan_code from subscriptions
         where user_id = $1 and status in ('trialing', 'active', 'past_due')
         order by current_period_end desc nulls last limit 1
        """,
        user_id,
    )
    if existing:
        raise BillingError(
            "subscription_exists",
            "Manage or change your current subscription in the billing portal.",
        )

    customer_id = await _get_or_create_customer(conn, user_id=user_id, email=email)

    session = stripe.checkout.Session.create(
        mode="subscription",
        customer=customer_id,
        line_items=[{"price": price_id, "quantity": 1}],
        success_url=f"{settings.web_base_url}/app/billing?status=success",
        cancel_url=f"{settings.web_base_url}/app/billing?status=cancel",
        allow_promotion_codes=True,
        client_reference_id=user_id,
        subscription_data={"metadata": {"user_id": user_id, "plan_code": plan_code}},
        locale="auto",
        # Invoices in the buyer's name: an agency needs its address and VAT number.
        # customer_update saves what Checkout collects onto the existing customer,
        # which is where subscription invoices read them.
        billing_address_collection="required",
        tax_id_collection={"enabled": True},
        customer_update={"name": "auto", "address": "auto"},
        consent_collection={"terms_of_service": "required"},
        custom_text={"terms_of_service_acceptance": {"message": _terms_acceptance(locale)}},
    )
    return str(session.url)


async def create_portal_url(conn: asyncpg.Connection, *, user_id: str) -> str:
    settings = get_settings()
    _ensure_stripe_configured()
    row = await conn.fetchrow(
        "select stripe_customer_id from profiles where user_id = $1", user_id
    )
    if not row or not row["stripe_customer_id"]:
        raise BillingError("customer_not_found", "No billing account is linked to this user.")
    options: dict[str, Any] = {}
    if settings.stripe_portal_configuration_id:
        # Written by ops/stripe/bootstrap.py: Starter <-> Pro, cancel at period end.
        options["configuration"] = settings.stripe_portal_configuration_id
    session = stripe.billing_portal.Session.create(
        customer=str(row["stripe_customer_id"]),
        return_url=f"{settings.web_base_url}/app/billing",
        **options,
    )
    return str(session.url)


def construct_event(payload: bytes, signature: str) -> stripe.Event:
    settings = get_settings()
    _ensure_stripe_configured()
    return stripe.Webhook.construct_event(payload, signature, settings.stripe_webhook_secret)


# ---------------- Webhook handlers ----------------


async def record_event(conn: asyncpg.Connection, event: stripe.Event) -> bool:
    """Returns True if we should process the event (new), False if duplicate."""
    payload_json = json.dumps(event.to_dict(), default=str)
    inserted = await conn.fetchrow(
        """
        insert into stripe_events (event_id, event_type, payload)
        values ($1, $2, $3::jsonb)
        on conflict (event_id) do nothing
        returning event_id
        """,
        event["id"],
        event["type"],
        payload_json,
    )
    return inserted is not None


async def _resolve_user_id(
    conn: asyncpg.Connection, *, customer_id: str | None, metadata_user_id: str | None
) -> str | None:
    if metadata_user_id:
        return metadata_user_id
    if customer_id:
        row = await conn.fetchrow(
            "select user_id from profiles where stripe_customer_id = $1",
            customer_id,
        )
        if row:
            return str(row["user_id"])
    return None


def _timestamp(value: Any) -> datetime | None:
    return datetime.fromtimestamp(int(value), tz=UTC) if value else None


def subscription_period(sub: dict[str, Any]) -> tuple[datetime | None, datetime | None]:
    """Current billing period of a subscription, in both payload shapes.

    API version 2025-03-31.basil moved current_period_start/end from the
    subscription to each subscription item; earlier versions keep them on the
    subscription. A ClipFactory subscription has exactly one item.
    """
    start, end = sub.get("current_period_start"), sub.get("current_period_end")
    items = (sub.get("items") or {}).get("data") or []
    if items and (start is None or end is None):
        start = start if start is not None else items[0].get("current_period_start")
        end = end if end is not None else items[0].get("current_period_end")
    return _timestamp(start), _timestamp(end)


def invoice_subscription_id(invoice: dict[str, Any]) -> str | None:
    """Subscription an invoice bills.

    Since 2025-03-31.basil it is invoice.parent.subscription_details.subscription;
    earlier versions use invoice.subscription. Either may be expanded.
    """
    ref = invoice.get("subscription")
    if not ref:
        parent = invoice.get("parent") or {}
        if parent.get("type", "subscription_details") == "subscription_details":
            ref = (parent.get("subscription_details") or {}).get("subscription")
    if isinstance(ref, dict):
        ref = ref.get("id")
    return str(ref) if ref else None


async def _upsert_subscription(
    conn: asyncpg.Connection,
    *,
    user_id: str,
    plan_code: str,
    sub: dict[str, Any],
) -> str:
    period_start, period_end = subscription_period(sub)
    canceled_at = _timestamp(sub.get("canceled_at"))
    row = await conn.fetchrow(
        """
        insert into subscriptions
          (user_id, plan_code, stripe_subscription_id, stripe_customer_id, status,
           current_period_start, current_period_end, cancel_at_period_end, canceled_at)
        values ($1, $2, $3, $4, $5, $6, $7, $8, $9)
        on conflict (stripe_subscription_id) do update
          set status = excluded.status,
              current_period_start = excluded.current_period_start,
              current_period_end = excluded.current_period_end,
              cancel_at_period_end = excluded.cancel_at_period_end,
              canceled_at = excluded.canceled_at,
              plan_code = excluded.plan_code,
              updated_at = now()
        returning id
        """,
        user_id,
        plan_code,
        sub["id"],
        sub.get("customer"),
        sub["status"],
        period_start,
        period_end,
        bool(sub.get("cancel_at_period_end", False)),
        canceled_at,
    )
    return str(row["id"])


async def _plan_code_for_subscription(
    conn: asyncpg.Connection, sub: dict[str, Any]
) -> str:
    """Use the billed Stripe price, never client-controlled or stale metadata."""
    items = (sub.get("items") or {}).get("data") or []
    if len(items) != 1:
        raise BillingError("unknown_subscription_price", "Subscription has no single plan price.")
    price_id = (items[0].get("price") or {}).get("id")
    if not price_id:
        raise BillingError("unknown_subscription_price", "Subscription price is missing.")
    row = await conn.fetchrow(
        "select code from plan_definitions where stripe_price_id = $1", price_id
    )
    if row:
        return str(row["code"])
    if price_id == get_settings().stripe_starter_price_id:
        return "starter"
    raise BillingError("unknown_subscription_price", "Subscription price is not configured.")


async def _grant_credits_once(
    conn: asyncpg.Connection,
    *,
    user_id: str,
    subscription_id: str,
    credits: int,
    reason: str,
    note: str,
) -> None:
    # Idempotency on credit grants: we rely on stripe_events being recorded before
    # this handler runs. If the event was already processed (record_event returned
    # False), the caller will skip this function entirely.
    await credits_svc.insert_ledger(
        conn,
        user_id=user_id,
        delta=credits,
        reason=reason,
        subscription_id=subscription_id,
        note=note,
    )


def _as_dict(value: Any) -> dict[str, Any]:
    """Plain dict for a Stripe payload object.

    The locked SDK (stripe 15) parses webhook payloads into StripeObjects that
    no longer behave like dicts: they have no ``.get``. Handlers read plain dicts.
    """
    if isinstance(value, dict):
        return value
    return value.to_dict()


# Exactly the events below; ops/stripe/bootstrap.py subscribes the endpoint to them.
HANDLED_EVENT_TYPES = (
    "checkout.session.completed",
    "invoice.paid",
    "customer.subscription.created",
    "customer.subscription.updated",
    "customer.subscription.deleted",
)


async def _add_period_credits(
    conn: asyncpg.Connection, *, subscription_id: str, sub: dict[str, Any], credits: int
) -> None:
    """Remember what this billing period received, for a later upgrade top-up."""
    period_start, _ = subscription_period(sub)
    if period_start is None:
        log.error("billing.period_credits.skip", reason="unknown_period",
                  subscription=sub.get("id"))
        return
    await conn.execute(
        """
        insert into subscription_period_credits (subscription_id, period_start, credits_granted)
        values ($1, $2, $3)
        on conflict (subscription_id, period_start) do update
          set credits_granted = subscription_period_credits.credits_granted
                                + excluded.credits_granted,
              updated_at = now()
        """,
        subscription_id,
        period_start,
        credits,
    )


async def _top_up_after_upgrade(
    conn: asyncpg.Connection,
    *,
    user_id: str,
    subscription_id: str,
    from_plan: str,
    to_plan: str,
    sub: dict[str, Any],
) -> None:
    """A plan switch inside a period grants what the period still lacks, at once.

    Starter -> Pro mid-month grants 1,000 - 300 credits. A period never receives
    more than its current plan's credits, so replays, downgrades and switching
    back and forth add nothing. Caller holds the subscription row lock.
    """
    period_start, _ = subscription_period(sub)
    if period_start is None:
        log.error("billing.upgrade.skip", reason="unknown_period", subscription=sub.get("id"))
        return
    rows = await conn.fetch(
        "select code, credits_per_period from plan_definitions where code = any($1::text[])",
        [from_plan, to_plan],
    )
    credits = {row["code"]: int(row["credits_per_period"]) for row in rows}
    granted = await conn.fetchval(
        """select credits_granted from subscription_period_credits
            where subscription_id = $1 and period_start = $2""",
        subscription_id,
        period_start,
    )
    if granted is None:
        # The period began before this ledger existed: it received the old plan's credits.
        granted = credits.get(from_plan, 0)
    missing = credits.get(to_plan, 0) - granted
    if missing <= 0:
        return
    await credits_svc.insert_ledger(
        conn,
        user_id=user_id,
        delta=missing,
        reason="upgrade_grant",
        subscription_id=subscription_id,
        note=f"Plan change {from_plan} -> {to_plan}",
    )
    await conn.execute(
        """
        insert into subscription_period_credits (subscription_id, period_start, credits_granted)
        values ($1, $2, $3)
        on conflict (subscription_id, period_start) do update
          set credits_granted = excluded.credits_granted, updated_at = now()
        """,
        subscription_id,
        period_start,
        granted + missing,
    )


async def handle_event(conn: asyncpg.Connection, event: stripe.Event) -> None:
    etype = event["type"]
    obj = _as_dict(event["data"]["object"])

    if etype == "checkout.session.completed":
        await _handle_checkout_completed(conn, obj)
    elif etype == "invoice.paid":
        await _handle_invoice_paid(conn, obj)
    elif etype in {"customer.subscription.updated", "customer.subscription.created"}:
        await _handle_subscription_updated(conn, obj)
    elif etype == "customer.subscription.deleted":
        await _handle_subscription_deleted(conn, obj)


async def _handle_checkout_completed(conn: asyncpg.Connection, session: dict[str, Any]) -> None:
    user_id = session.get("client_reference_id") or await _resolve_user_id(
        conn,
        customer_id=session.get("customer"),
        metadata_user_id=(session.get("metadata") or {}).get("user_id"),
    )
    sub_id = session.get("subscription")
    if not user_id or not sub_id:
        log.warning("billing.checkout.skip", reason="missing_user_or_subscription")
        return

    _ensure_stripe_configured()
    sub = stripe.Subscription.retrieve(sub_id).to_dict()
    plan_code = await _plan_code_for_subscription(conn, sub)
    plan_row = await conn.fetchrow(
        "select credits_per_period from plan_definitions where code = $1",
        plan_code,
    )
    if not plan_row:
        raise BillingError("plan_unavailable", "Subscription plan is not configured.")
    credits = int(plan_row["credits_per_period"])

    db_sub_id = await _upsert_subscription(conn, user_id=user_id, plan_code=plan_code, sub=sub)
    await _grant_credits_once(
        conn,
        user_id=user_id,
        subscription_id=db_sub_id,
        credits=credits,
        reason="subscription_grant",
        note=f"Stripe checkout {session.get('id', '')}",
    )
    await _add_period_credits(conn, subscription_id=db_sub_id, sub=sub, credits=credits)


async def _handle_invoice_paid(conn: asyncpg.Connection, invoice: dict[str, Any]) -> None:
    if invoice.get("billing_reason") != "subscription_cycle":
        return  # initial invoice is handled by checkout.completed
    sub_id = invoice_subscription_id(invoice)
    if not sub_id:
        log.error("billing.renewal.skip", reason="invoice_without_subscription",
                  invoice=invoice.get("id"))
        return

    _ensure_stripe_configured()
    sub = stripe.Subscription.retrieve(sub_id).to_dict()
    plan_code = await _plan_code_for_subscription(conn, sub)
    # Row lock: a concurrent plan change must see this period's renewal grant.
    sub_row = await conn.fetchrow(
        "select id, user_id from subscriptions where stripe_subscription_id = $1 for update",
        sub_id,
    )
    if sub_row is None:
        log.error("billing.renewal.skip", reason="unknown_subscription",
                  invoice=invoice.get("id"), subscription=sub_id)
        return

    plan_row = await conn.fetchrow(
        "select credits_per_period from plan_definitions where code = $1",
        plan_code,
    )
    if not plan_row:
        raise BillingError("plan_unavailable", "Subscription plan is not configured.")
    credits = int(plan_row["credits_per_period"])
    await _upsert_subscription(
        conn,
        user_id=str(sub_row["user_id"]),
        plan_code=plan_code,
        sub=sub,
    )
    await _grant_credits_once(
        conn,
        user_id=str(sub_row["user_id"]),
        subscription_id=str(sub_row["id"]),
        credits=credits,
        reason="subscription_renewal",
        note=f"Stripe invoice {invoice.get('id', '')}",
    )
    await _add_period_credits(conn, subscription_id=str(sub_row["id"]), sub=sub, credits=credits)


async def _handle_subscription_updated(conn: asyncpg.Connection, sub: dict[str, Any]) -> None:
    user_id = await _resolve_user_id(
        conn,
        customer_id=sub.get("customer"),
        metadata_user_id=(sub.get("metadata") or {}).get("user_id"),
    )
    if not user_id:
        log.warning("billing.subscription.skip", reason="unknown_customer",
                    subscription=sub.get("id"))
        return
    plan_code = await _plan_code_for_subscription(conn, sub)
    # Lock before reading the plan: two concurrent events must not both top up.
    previous = await conn.fetchrow(
        "select plan_code from subscriptions where stripe_subscription_id = $1 for update",
        sub.get("id"),
    )
    db_sub_id = await _upsert_subscription(conn, user_id=user_id, plan_code=plan_code, sub=sub)
    if previous is not None and previous["plan_code"] != plan_code:
        await _top_up_after_upgrade(
            conn,
            user_id=user_id,
            subscription_id=db_sub_id,
            from_plan=str(previous["plan_code"]),
            to_plan=plan_code,
            sub=sub,
        )


async def _handle_subscription_deleted(conn: asyncpg.Connection, sub: dict[str, Any]) -> None:
    await conn.execute(
        """
        update subscriptions
           set status = 'canceled', canceled_at = now(), updated_at = now()
         where stripe_subscription_id = $1
        """,
        sub.get("id"),
    )
