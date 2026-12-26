from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any, NamedTuple
from uuid import UUID

import asyncpg
import stripe
import structlog

from ..settings import SHARED_SECRET_BYTES, get_settings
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


class WebhookRetry(Exception):
    """A transient failure: answer 503 so that Stripe delivers the event again."""


# Failures worth a Stripe retry: network, Stripe's own errors, a key fixed later,
# and a database (or its pooler) that is unreachable, restarting, overloaded or
# locked. Anything else is permanent for that event: it is stored with its error
# and answered 200 (see process_webhook_event).
TRANSIENT_ERRORS: tuple[type[BaseException], ...] = (
    stripe.APIConnectionError,
    stripe.APIError,
    stripe.RateLimitError,
    stripe.AuthenticationError,
    stripe.PermissionError,
    asyncpg.PostgresConnectionError,
    asyncpg.InterfaceError,
    asyncpg.exceptions.TransactionRollbackError,
    asyncpg.InsufficientResourcesError,
    asyncpg.OperatorInterventionError,
    asyncpg.InternalServerError,
    asyncpg.LockNotAvailableError,
    asyncpg.IdleInTransactionSessionTimeoutError,
    ConnectionError,
    TimeoutError,
)

# Statuses that already hold a subscription: a second checkout is refused. Not
# 'incomplete', which a refused card or an unanswered 3-D Secure leaves behind: its Checkout
# session is closed before a new one opens, so both can never be paid.
_CHECKOUT_BLOCKING_STATUSES = ("trialing", "active", "past_due", "unpaid", "paused")

_LIVE_STATUSES = ("trialing", "active", "past_due")


# The SDK waits 80 seconds and tries three times by default: four minutes for one click.
_HTTP_CLIENT = stripe.new_default_http_client(timeout=10)


def _ensure_stripe_configured() -> None:
    settings = get_settings()
    if not settings.stripe_secret_key:
        raise BillingError("billing_unavailable", "Billing is not configured yet.")
    stripe.api_key = settings.stripe_secret_key
    stripe.api_version = STRIPE_API_VERSION
    stripe.default_http_client = _HTTP_CLIENT
    stripe.max_network_retries = 1


def _is_test_key(secret_key: str) -> bool:
    return secret_key.startswith(("sk_test_", "rk_test_"))


async def _stripe(call: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    """Run a blocking Stripe SDK call off the event loop: a slow Stripe must not
    freeze every other request of the API."""
    return await asyncio.to_thread(call, *args, **kwargs)


# A request waiting for Stripe keeps a database connection, for its lock. A slow Stripe
# must not take them all (settings.db_pool_max): every other page would wait with it.
_STRIPE_SLOTS = 4
_STRIPE_SLOT_WAIT_SECONDS = 15.0
_stripe_slots = asyncio.Semaphore(_STRIPE_SLOTS)


@asynccontextmanager
async def stripe_connection(pool: asyncpg.Pool) -> AsyncIterator[asyncpg.Connection]:
    """A database connection for work that calls Stripe; TimeoutError when Stripe is stuck."""
    await asyncio.wait_for(_stripe_slots.acquire(), _STRIPE_SLOT_WAIT_SECONDS)
    try:
        async with pool.acquire() as conn:
            yield conn
    finally:
        _stripe_slots.release()


async def _customer_is_gone(customer_id: str) -> bool:
    """Deleted in the Dashboard, or created with a test key before the live one."""
    try:
        customer = await _stripe(stripe.Customer.retrieve, customer_id)
    except stripe.InvalidRequestError as exc:
        if exc.code == "resource_missing":
            return True
        raise
    return bool(getattr(customer, "deleted", False))


def _account_not_found() -> BillingError:
    """A deleted account, whose token has not expired yet."""
    return BillingError("account_not_found", "This account no longer exists.")


async def _get_or_create_customer(
    conn: asyncpg.Connection, *, user_id: str, email: str | None
) -> str:
    """Ensures the user has a usable Stripe customer; returns its id."""
    _ensure_stripe_configured()
    row = await conn.fetchrow(
        "select stripe_customer_id from profiles where user_id = $1",
        user_id,
    )
    if row is None:
        raise _account_not_found()
    known = row["stripe_customer_id"]
    if known and not await _customer_is_gone(known):
        return str(known)

    customer = await _stripe(stripe.Customer.create, email=email, metadata={"user_id": user_id})
    owner = await conn.fetchval(
        "update profiles set stripe_customer_id = $1 where user_id = $2 returning user_id",
        customer.id,
        user_id,
    )
    if owner is None:  # deleted meanwhile
        raise _account_not_found()
    return str(customer.id)


def _subscription_exists() -> BillingError:
    return BillingError(
        "subscription_exists", "Manage or change your current subscription in the billing portal."
    )


def _payment_received() -> BillingError:
    """Stripe has a payment this database does not know yet: see ``sync_account``."""
    return BillingError(
        "payment_received", "This account has already paid; its plan is being activated."
    )


async def _expire_open_checkout_sessions(customer_id: str) -> None:
    """Close the customer's open Checkout sessions: each could become a paid subscription."""
    sessions = await _stripe(
        stripe.checkout.Session.list, customer=customer_id, status="open", limit=20
    )
    for session in sessions.data:
        try:
            await _stripe(stripe.checkout.Session.expire, session.id)
        except stripe.InvalidRequestError:
            # Only an open session can be expired: this one closed meanwhile.
            current = await _stripe(stripe.checkout.Session.retrieve, session.id)
            if current.status == "complete":
                raise _payment_received() from None  # paid in another tab just now
            if current.status != "expired":
                raise
        log.info("billing.checkout.expired_open_session", session=session.id)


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
    if settings.env == "prod" and _is_test_key(settings.stripe_secret_key):
        # In test mode the card 4242 4242 4242 4242 "pays": on the public site it
        # would hand real credits and downloads to anyone. Only admins may try it.
        if not await conn.fetchval("select is_admin from profiles where user_id = $1", user_id):
            raise BillingError("plan_unavailable", "This plan is not available for checkout yet.")

    # One checkout at a time per account: two clicks, two tabs or two devices
    # wait for each other on this lock, and the second sees what the first did.
    lock = "select pg_advisory_xact_lock(hashtext($1))"
    async with conn.transaction():
        # Committed on its own: a Stripe failure later must not orphan the customer.
        await conn.execute(lock, f"checkout:{user_id}")
        customer_id = await _get_or_create_customer(conn, user_id=user_id, email=email)
    async with conn.transaction():
        await conn.execute(lock, f"checkout:{user_id}")
        # The free trial has no subscription row, so trial accounts can buy.
        if await conn.fetchrow(
            "select 1 from subscriptions where user_id = $1 and status::text = any($2) limit 1",
            user_id,
            _CHECKOUT_BLOCKING_STATUSES,
        ):
            raise _subscription_exists()
        # Only the newest session can be paid: an older one left open in another tab
        # would otherwise become a second subscription.
        await _expire_open_checkout_sessions(customer_id)
        # A session paid a moment ago is complete, no longer open, and its webhook may
        # still be on the way: Stripe knows the subscription before the database does.
        # Without a status filter Stripe lists every subscription not canceled.
        known = await _stripe(stripe.Subscription.list, customer=customer_id, limit=20)
        statuses = {sub.status for sub in known.data}
        if statuses & set(_LIVE_STATUSES):
            raise _payment_received()
        if statuses & set(_CHECKOUT_BLOCKING_STATUSES):
            raise _subscription_exists()  # unpaid or paused: settled in the portal
        session = await _stripe(
            stripe.checkout.Session.create,
            mode="subscription",
            # Cards, Apple Pay and Google Pay included: the plan opens with the payment.
            payment_method_types=["card"],
            customer=customer_id,
            line_items=[{"price": price_id, "quantity": 1}],
            success_url=f"{settings.web_base_url}/app/billing?status=success",
            cancel_url=f"{settings.web_base_url}/app/billing?status=cancel",
            allow_promotion_codes=True,
            client_reference_id=user_id,
            metadata={"user_id": user_id, "plan_code": plan_code},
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
        # Written by ops/stripe/bootstrap.py (plans on sale, cancel at period end).
        options["configuration"] = settings.stripe_portal_configuration_id
    session = await _stripe(
        stripe.billing_portal.Session.create,
        customer=str(row["stripe_customer_id"]),
        return_url=f"{settings.web_base_url}/app/billing",
        **options,
    )
    return str(session.url)


def construct_event(payload: bytes, signature: str) -> stripe.Event:
    secret = get_settings().stripe_webhook_secret
    _ensure_stripe_configured()
    if len(secret) < SHARED_SECRET_BYTES:
        # Never filled: anybody could sign, and Stripe's own messages would be refused.
        log.error("stripe.webhook.secret_missing")
        raise stripe.SignatureVerificationError("no webhook secret", signature, payload)
    return stripe.Webhook.construct_event(payload, signature, secret)


# ---------------- Stripe payload shapes ----------------


def _timestamp(value: Any) -> datetime | None:
    return datetime.fromtimestamp(int(value), tz=UTC) if value else None


def _ref_id(ref: Any) -> str | None:
    """Id of a Stripe reference, whether it is an id or an expanded object."""
    if isinstance(ref, dict):
        ref = ref.get("id")
    return str(ref) if ref else None


def _as_dict(value: Any) -> dict[str, Any]:
    """Plain dict for a Stripe payload object.

    The locked SDK (stripe 15) parses webhook payloads into StripeObjects that
    no longer behave like dicts: they have no ``.get``. Handlers read plain dicts.
    """
    if isinstance(value, dict):
        return value
    return value.to_dict()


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
    return _ref_id(ref)


def invoice_line_price_id(line: dict[str, Any]) -> str | None:
    """Price an invoice line bills: pricing.price_details.price since basil, price before."""
    ref = ((line.get("pricing") or {}).get("price_details") or {}).get("price")
    return _ref_id(ref or line.get("price"))


def invoice_line_product_id(line: dict[str, Any]) -> str | None:
    """Product of the price an invoice line bills, in the same two shapes."""
    details = (line.get("pricing") or {}).get("price_details") or line.get("price")
    return _ref_id(details.get("product")) if isinstance(details, dict) else None


def _subscription_id_of(event_type: str, obj: dict[str, Any]) -> str | None:
    if event_type == "checkout.session.completed":
        return _ref_id(obj.get("subscription"))
    if event_type.startswith("customer.subscription."):
        return _ref_id(obj.get("id"))
    if event_type == "invoice.paid":
        return invoice_subscription_id(obj)
    return None


# ---------------- Plans and subscriptions ----------------


# Product ids are fixed by ops/stripe/bootstrap.py; prices come and go under them.
_PLAN_BY_PRODUCT = {"clipfactory_starter": "starter", "clipfactory_pro": "pro"}


async def _plan_for_price(
    conn: asyncpg.Connection, price_id: str | None, product_id: str | None
) -> str | None:
    """Plan a Stripe price sells: the price on sale, else any price of its product.

    After a price change, existing subscribers keep paying the previous price: it
    is no longer in plan_definitions, but it still belongs to the plan's product.
    """
    if not price_id:
        return None
    row = await conn.fetchrow(
        "select code from plan_definitions where stripe_price_id = $1", price_id
    )
    if row:
        return str(row["code"])
    if price_id == get_settings().stripe_starter_price_id:
        return "starter"
    return _PLAN_BY_PRODUCT.get(product_id or "")


async def _plan_code_for_subscription(
    conn: asyncpg.Connection, sub: dict[str, Any]
) -> str:
    """Use the billed Stripe price, never client-controlled or stale metadata."""
    items = (sub.get("items") or {}).get("data") or []
    if len(items) != 1:
        raise BillingError("unknown_subscription_price", "Subscription has no single plan price.")
    price = items[0].get("price")
    price_id = _ref_id(price)
    product_id = _ref_id(price.get("product")) if isinstance(price, dict) else None
    plan_code = await _plan_for_price(conn, price_id, product_id)
    if plan_code is None:
        raise BillingError(
            "unknown_subscription_price", f"Price {price_id} is not a ClipFactory plan."
        )
    return plan_code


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
        _ref_id(sub.get("customer")),
        sub["status"],
        period_start,
        period_end,
        bool(sub.get("cancel_at_period_end", False)),
        canceled_at,
    )
    return str(row["id"])


async def _account_exists(conn: asyncpg.Connection, candidate: Any) -> str | None:
    try:
        user_id = str(UUID(str(candidate)))
    except ValueError:
        return None
    if await conn.fetchval("select 1 from profiles where user_id = $1", user_id):
        return user_id
    return None


async def _subscription_owner(
    conn: asyncpg.Connection,
    *,
    sub: dict[str, Any],
    event_type: str,
    event_object: dict[str, Any],
) -> str | None:
    """The account a subscription belongs to: checkout reference, then the
    subscription's metadata, then the Stripe customer saved on the profile."""
    candidates = [(sub.get("metadata") or {}).get("user_id")]
    if event_type == "checkout.session.completed":
        candidates.insert(0, event_object.get("client_reference_id"))
    for candidate in candidates:
        if candidate and (user_id := await _account_exists(conn, candidate)):
            return user_id
    customer_id = _ref_id(sub.get("customer"))
    if customer_id:
        row = await conn.fetchrow(
            "select user_id from profiles where stripe_customer_id = $1", customer_id
        )
        if row:
            return str(row["user_id"])
    return None


async def _sync_subscription(
    conn: asyncpg.Connection, *, user_id: str, sub: dict[str, Any]
) -> tuple[str | None, list[str]]:
    """Write Stripe's current state of the subscription. Returns its row id and issues."""
    issues: list[str] = []
    existing = await conn.fetchrow(
        "select plan_code from subscriptions where stripe_subscription_id = $1", sub["id"]
    )
    try:
        plan_code = await _plan_code_for_subscription(conn, sub)
    except BillingError as exc:
        if existing is None:
            return None, [f"subscription {sub['id']} not recorded: {exc.message}"]
        plan_code = str(existing["plan_code"])
        issues.append(f"subscription {sub['id']}: {exc.message} Plan kept as {plan_code}.")
    if sub.get("status") in _LIVE_STATUSES:
        other = await conn.fetchval(
            f"""select stripe_subscription_id from subscriptions
                 where user_id = $1 and status in {_LIVE_STATUSES}
                   and stripe_subscription_id is distinct from $2
                 limit 1""",
            user_id,
            sub["id"],
        )
        if other:
            issues.append(
                f"account {user_id} has two live subscriptions ({other}, {sub['id']}): "
                "cancel and refund the newer one"
            )
    return await _upsert_subscription(conn, user_id=user_id, plan_code=plan_code, sub=sub), issues


# ---------------- Credits ----------------

# Credits are granted only when an invoice is paid, never on a checkout or a
# subscription update. The billing reason names the ledger entry.
_INVOICE_CREDIT_REASONS = {
    "subscription_create": "subscription_grant",
    "subscription_cycle": "subscription_renewal",
    "subscription_update": "upgrade_grant",
}

# What the version before subscription_period_credits granted for the period $2 to $3.
# It granted once a period's invoice was paid: at its opening, or weeks into it when the
# card had to be retried. Only the opening tells such a late grant from the next period's
# (the hour before it: Stripe's clock and the database's are not the same).
_UNRECORDED_GRANTS_SQL = """
    select coalesce(sum(in_clips), 0) from credit_ledger
     where subscription_id = $1 and stripe_invoice_id is null and delta > 0
       and created_at between $2::timestamptz - interval '1 hour' and $3
"""


async def _invoice_lines(invoice: dict[str, Any]) -> list[dict[str, Any]]:
    lines = invoice.get("lines") or {}
    data = list(lines.get("data") or [])
    if data and not lines.get("has_more"):
        return data

    def fetch_all() -> list[dict[str, Any]]:
        listed = stripe.Invoice.list_lines(invoice["id"], limit=100)
        return [line.to_dict() for line in listed.auto_paging_iter()]

    return await _stripe(fetch_all)


async def _credit_paid_invoice(
    conn: asyncpg.Connection,
    *,
    user_id: str,
    subscription_id: str,
    sub: dict[str, Any],
    invoice: dict[str, Any],
) -> str | None:
    """Top the invoice's billing period up to the credits of the plan it paid for.

    The plan and the period come from the paid invoice's lines, never from the
    subscription as it is now: a renewal paid an hour after an upgrade still
    paid for the old plan. A period never receives more than its plan's
    credits, so the upgrade's prorated invoice and the renewal of the same
    period, in any order, add up to the higher plan only (1,000, not 1,300 or
    1,700), and replays add nothing.
    """
    reason = _INVOICE_CREDIT_REASONS.get(invoice.get("billing_reason") or "")
    if reason is None:
        return None
    paid: tuple[int, str] | None = None  # (period end, plan)
    other_prices = []
    for line in await _invoice_lines(invoice):
        price_id = invoice_line_price_id(line)
        end = (line.get("period") or {}).get("end")
        if not price_id or not end or (line.get("amount") or 0) < 0:
            continue  # below zero: the unused time of the previous price, credited back
        plan = await _plan_for_price(conn, price_id, invoice_line_product_id(line))
        if plan is None:
            other_prices.append(price_id)  # sold on the same invoice, whatever its period
        elif paid is None or int(end) > paid[0]:
            paid = (int(end), plan)
    if paid is None:
        return (
            f"invoice {invoice.get('id')}: no line sells a ClipFactory plan "
            f"(prices: {', '.join(other_prices) or 'none'}), no credits granted"
        )
    period_end, plan_code = _timestamp(paid[0]), paid[1]
    # Never the line's own start: a proration line starts at the upgrade, after the opening.
    # Stripe only tells the opening of the current period; a month is 31 days at most.
    current_start, current_end = subscription_period(sub)
    period_start = (
        current_start if current_end == period_end else period_end - timedelta(days=31)
    )
    credits = int(
        await conn.fetchval(
            "select credits_per_period from plan_definitions where code = $1", plan_code
        )
    )
    granted = int(
        await conn.fetchval(
            """select coalesce(max(credits_granted), 0) from subscription_period_credits
                where subscription_id = $1 and period_end = $2""",
            subscription_id,
            period_end,
        )
        or await conn.fetchval(
            _UNRECORDED_GRANTS_SQL, subscription_id, period_start, period_end
        )
    )
    if credits > granted:
        await credits_svc.insert_ledger(
            conn,
            user_id=user_id,
            delta=credits - granted,
            reason=reason,
            subscription_id=subscription_id,
            note=f"Stripe invoice {invoice['id']} ({plan_code})",
            stripe_invoice_id=invoice["id"],
        )
    await conn.execute(
        """
        insert into subscription_period_credits (subscription_id, period_end, credits_granted)
        values ($1, $2, $3)
        on conflict (subscription_id, period_end) do update
          set credits_granted = excluded.credits_granted, updated_at = now()
        """,
        subscription_id,
        period_end,
        max(credits, granted),
    )
    return None


async def _apply_subscription(
    conn: asyncpg.Connection,
    *,
    user_id: str,
    sub: dict[str, Any],
    paid_invoice: dict[str, Any] | None,
) -> list[str]:
    """Write Stripe's state and credit the paid invoice. Returns what a human must look at."""
    subscription_id, issues = await _sync_subscription(conn, user_id=user_id, sub=sub)
    if subscription_id is None:
        return issues
    if paid_invoice is not None:
        issue = await _credit_paid_invoice(
            conn, user_id=user_id, subscription_id=subscription_id, sub=sub, invoice=paid_invoice
        )
        if issue:
            issues.append(issue)
    # The plan opens with its first credits. Stripe already calls a subscription active
    # while a delayed payment is on its way.
    await conn.execute(
        """update subscriptions s set status = 'incomplete'
            where s.id = $1 and s.status in ('trialing', 'active')
              and not exists (select 1 from credit_ledger l
                               where l.subscription_id = s.id and l.delta > 0)""",
        subscription_id,
    )
    return issues


# ---------------- Refunds and disputes ----------------

# The bank has taken the money back. In an inquiry ("warning_...") it has not, and a won
# dispute returns it.
_MONEY_TAKEN_STATUSES = ("needs_response", "under_review", "lost")


class ReturnedMoney(NamedTuple):
    amount: int  # cents refunded or disputed, never more than was paid
    paid: int
    dispute_lost: bool


async def _plan_invoice_of(payment: dict[str, Any]) -> dict[str, Any] | None:
    """The subscription invoice behind a charge or a dispute, None for any other payment.

    Since 2025-03-31.basil neither names its invoice: Stripe finds it by payment intent.
    """
    payment_intent = _ref_id(payment.get("payment_intent"))
    if not payment_intent:
        return None
    found = await _stripe(
        stripe.InvoicePayment.list,
        payment={"type": "payment_intent", "payment_intent": payment_intent},
        expand=["data.invoice"],
        limit=1,
    )
    invoice = _as_dict(found.data[0].invoice) if found.data else {}
    return invoice if invoice_subscription_id(invoice) and invoice["status"] == "paid" else None


async def _returned_money(charge_id: str) -> ReturnedMoney:
    charge = await _stripe(stripe.Charge.retrieve, charge_id)
    disputes = (await _stripe(stripe.Dispute.list, charge=charge_id)).data
    returned = charge.amount_refunded + sum(
        dispute.amount for dispute in disputes if dispute.status in _MONEY_TAKEN_STATUSES
    )
    return ReturnedMoney(
        amount=min(returned, charge.amount),
        paid=charge.amount,
        dispute_lost=any(dispute.status == "lost" for dispute in disputes),
    )


async def _follow_returned_money(
    conn: asyncpg.Connection, *, user_id: str, invoice_id: str, money: ReturnedMoney
) -> str | None:
    """Keep the credits an invoice brought in proportion to the money kept.

    The ledger says what the invoice brought and what was taken back so far, so an event
    delivered twice or late changes nothing, and a dispute won gives the credits back.
    Credits already spent leave a negative balance, settled by the next payment.
    """
    row = await conn.fetchrow(
        """select (array_agg(subscription_id))[1] as subscription_id,
                  coalesce(sum(in_clips) filter (where reason <> 'payment_reversed'), 0) as brought,
                  coalesce(-sum(in_clips) filter (where reason = 'payment_reversed'), 0) as taken
             from credit_ledger where stripe_invoice_id = $1""",
        invoice_id,
    )
    if money.amount and not row["brought"]:
        return f"invoice {invoice_id}: money returned, but it brought no credits here"
    owed = int(row["brought"]) * money.amount // money.paid
    if owed != row["taken"]:
        await credits_svc.insert_ledger(
            conn,
            user_id=user_id,
            delta=int(row["taken"]) - owed,
            reason="payment_reversed",
            subscription_id=row["subscription_id"],
            note=f"Stripe invoice {invoice_id}: {money.amount} of {money.paid} cents returned",
            stripe_invoice_id=invoice_id,
        )
    return None


# ---------------- Webhook ----------------

_MONEY_BACK_EVENT_TYPES = (
    "charge.refunded",
    "charge.dispute.created",
    "charge.dispute.funds_withdrawn",
    "charge.dispute.funds_reinstated",
    "charge.dispute.closed",
)
# Exactly the events below; ops/stripe/bootstrap.py subscribes the endpoint to them.
HANDLED_EVENT_TYPES = (
    "checkout.session.completed",
    "invoice.paid",
    "customer.subscription.created",
    "customer.subscription.updated",
    "customer.subscription.deleted",
    *_MONEY_BACK_EVENT_TYPES,
)


async def _lock_subscription(conn: asyncpg.Connection, subscription_ref: str) -> None:
    await conn.execute(
        "select pg_advisory_xact_lock(hashtext($1))", f"stripe-subscription:{subscription_ref}"
    )


async def record_event(conn: asyncpg.Connection, event: stripe.Event) -> bool:
    """Store the event; True when it still has to be processed.

    An event that could not be applied, or only in part, keeps processed_at empty
    and its error. It is applied again when Stripe delivers it again, e.g. with
    "Resend" in the Dashboard once the cause is fixed: every step is idempotent.
    """
    payload_json = json.dumps(event.to_dict(), default=str)
    row = await conn.fetchrow(
        """
        insert into stripe_events (event_id, event_type, payload)
        values ($1, $2, $3::jsonb)
        on conflict (event_id) do update
          set payload = excluded.payload, error = null
          where stripe_events.processed_at is null
        returning event_id
        """,
        event["id"],
        event["type"],
        payload_json,
    )
    return row is not None


async def handle_event(conn: asyncpg.Connection, event: stripe.Event) -> str | None:
    """Apply one event inside the caller's transaction.

    Returns what a human must look at (what could be applied is kept, and the event
    stays open so that it can be replayed), or None.
    """
    event_type = event["type"]
    if event_type not in HANDLED_EVENT_TYPES:
        return None
    _ensure_stripe_configured()
    obj = _as_dict(event["data"]["object"])
    paid_invoice = obj if event_type == "invoice.paid" else None
    charge_id = None
    if event_type in _MONEY_BACK_EVENT_TYPES:
        charge_id = _ref_id(obj.get("charge")) or obj["id"]  # of the dispute, or the charge itself
        paid_invoice = await _plan_invoice_of(obj)
        if paid_invoice is None:
            return None  # the payment of something else than a plan
        subscription_ref = invoice_subscription_id(paid_invoice)
    else:
        subscription_ref = _subscription_id_of(event_type, obj)
    if not subscription_ref:
        return f"{event_type} {obj.get('id')}: no subscription to apply"

    # Events of one subscription are applied one at a time, and the state written
    # is Stripe's current state, read inside that lock: an event delivered late,
    # out of order or replayed days later can never write an older state.
    await _lock_subscription(conn, subscription_ref)
    sub = _as_dict(await _stripe(stripe.Subscription.retrieve, subscription_ref))
    user_id = await _subscription_owner(
        conn, sub=sub, event_type=event_type, event_object=obj
    )
    if user_id is None:
        return (
            f"subscription {subscription_ref}: no ClipFactory account for customer "
            f"{_ref_id(sub.get('customer'))}"
        )
    money = await _returned_money(charge_id) if charge_id else None
    if money and money.dispute_lost and sub["status"] != "canceled":
        # The Dashboard can also do it, as soon as a payment is disputed.
        sub = _as_dict(await _stripe(stripe.Subscription.cancel, subscription_ref))
    issues = await _apply_subscription(conn, user_id=user_id, sub=sub, paid_invoice=paid_invoice)
    if money:
        issue = await _follow_returned_money(
            conn, user_id=user_id, invoice_id=paid_invoice["id"], money=money
        )
        if issue:
            issues.append(issue)
    return "; ".join(issues) or None


class AccountSync(NamedTuple):
    active: bool  # a live plan at Stripe
    changed: bool  # something was written here


_ACCOUNT_SQL = """
    select (select coalesce(sum(delta), 0) from credit_ledger where user_id = $1) as balance,
           (select array_agg((plan_code, status, current_period_end, cancel_at_period_end)::text
                             order by id)
              from subscriptions where user_id = $1) as plans
"""


async def sync_account(pool: asyncpg.Pool, *, user_id: str) -> AccountSync:
    """Apply what Stripe has for this account, without waiting for its webhooks.

    A webhook missed while this machine restarts comes back minutes to hours later;
    the buyer is in front of the page now. Same lock, same writes and same top-up per
    billing period as the webhook: whichever comes second adds nothing. The plans
    believed live here are read again too: one of them may have ended.
    """
    _ensure_stripe_configured()
    async with stripe_connection(pool) as conn:
        customer_id = await conn.fetchval(
            "select stripe_customer_id from profiles where user_id = $1", user_id
        )
        if not customer_id:
            return AccountSync(active=False, changed=False)
        before = await conn.fetchrow(_ACCOUNT_SQL, user_id)
        try:
            known = await _stripe(stripe.Subscription.list, customer=customer_id, limit=20)
        except stripe.InvalidRequestError as exc:
            if exc.code == "resource_missing":
                # No such customer any more: the next checkout makes a new one.
                return AccountSync(active=False, changed=False)
            raise
        live = [sub.id for sub in known.data if sub.status in _LIVE_STATUSES]
        here = await conn.fetch(
            "select stripe_subscription_id from subscriptions where user_id = $1"
            " and stripe_subscription_id is not null and status::text = any($2)",
            user_id,
            _LIVE_STATUSES,
        )
        for subscription_ref in dict.fromkeys([*live, *(row[0] for row in here)]):
            async with conn.transaction():
                await _lock_subscription(conn, subscription_ref)
                try:
                    sub = _as_dict(
                        await _stripe(
                            stripe.Subscription.retrieve,
                            subscription_ref,
                            expand=["latest_invoice"],
                        )
                    )
                except stripe.InvalidRequestError as exc:
                    if exc.code != "resource_missing":
                        raise
                    # Bought with the other key (test or live): not this one's to judge.
                    log.error("billing.sync.unknown_subscription", user_id=user_id)
                    continue
                invoice = sub.get("latest_invoice")
                paid = isinstance(invoice, dict) and invoice.get("status") == "paid"
                issues = await _apply_subscription(
                    conn, user_id=user_id, sub=sub, paid_invoice=invoice if paid else None
                )
            if issues:
                log.error("billing.sync.needs_attention", user_id=user_id, issue="; ".join(issues))
        after = await conn.fetchrow(_ACCOUNT_SQL, user_id)
        return AccountSync(active=bool(live), changed=before != after)


# This copy may be behind Stripe: no plan although the account opened Checkout, a period
# that is over, or one not credited yet. Never the case of a subscriber in good standing,
# nor of an account that never went to pay: neither ever waits for Stripe.
_BEHIND_SQL = """
    select p.stripe_customer_id is not null and (
             not exists (select 1 from subscriptions s
                          where s.user_id = p.user_id and s.status in ('trialing', 'active'))
             or exists (select 1 from subscriptions s
                         where s.user_id = p.user_id and s.status in ('trialing', 'active')
                           and s.stripe_subscription_id is not null
                           and (s.current_period_end < now()
                                or not exists (select 1 from subscription_period_credits c
                                                where c.subscription_id = s.id
                                                  and c.period_end = s.current_period_end))))
      from profiles p
     where p.user_id = $1
"""
_REFRESH_TIMEOUT_SECONDS = 6.0


async def refresh_if_behind(pool: asyncpg.Pool, *, user_id: str) -> None:
    """Read Stripe before an answer that depends on the plan, when this copy may be old.

    A lost webhook must neither refuse someone who paid nor serve someone who stopped
    paying. If Stripe does not answer, the decision is made with what is known here.
    """
    if not await pool.fetchval(_BEHIND_SQL, user_id):
        return
    try:
        await asyncio.wait_for(sync_account(pool, user_id=user_id), _REFRESH_TIMEOUT_SECONDS)
    except (BillingError, stripe.StripeError, TimeoutError) as exc:
        log.warning("billing.refresh.unavailable", user_id=user_id, err=type(exc).__name__)


async def _record_failed_event(pool: asyncpg.Pool, event: stripe.Event, error: str) -> None:
    async with pool.acquire() as conn:
        await conn.execute(
            """
            insert into stripe_events (event_id, event_type, payload, error)
            values ($1, $2, $3::jsonb, $4)
            on conflict (event_id) do update
              set error = excluded.error
              where stripe_events.processed_at is null
            """,
            event["id"],
            event["type"],
            json.dumps(event.to_dict(), default=str),
            error,
        )


async def process_webhook_event(pool: asyncpg.Pool, event: stripe.Event) -> str:
    """Apply one verified Stripe event exactly once.

    Returns 'processed', 'duplicate', 'needs_attention' (applied in part: a price or
    an account is missing on our side) or 'failed'. The last two are kept open in
    stripe_events with their error, logged, and answered normally, so they neither
    loop for three days nor disappear. Raises WebhookRetry for a transient failure
    (answer 503: Stripe retries).
    """
    try:
        async with stripe_connection(pool) as conn, conn.transaction():
            if not await record_event(conn, event):
                return "duplicate"
            issue = await handle_event(conn, event)
            await conn.execute(
                "update stripe_events set error = $2, "
                "processed_at = case when $2::text is null then now() end where event_id = $1",
                event["id"],
                issue,
            )
    except TRANSIENT_ERRORS as exc:
        raise WebhookRetry(f"{type(exc).__name__}: {exc}") from exc
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"[:1000]
        try:
            await _record_failed_event(pool, event, error)
        except TRANSIENT_ERRORS as record_exc:
            raise WebhookRetry("the failure could not be recorded") from record_exc
        log.error(
            "stripe.webhook.failed", event_id=event["id"], event_type=event["type"], err=error
        )
        return "failed"
    if issue:
        log.error(
            "stripe.webhook.needs_attention",
            event_id=event["id"],
            event_type=event["type"],
            issue=issue,
        )
        return "needs_attention"
    return "processed"
