"""Stripe webhooks on the real schema, through the real processing path.

Every event is signed, parsed by the locked SDK (billing.construct_event) and
applied by billing.process_webhook_event, the function POST /stripe/webhook
calls. Stripe itself is simulated: `stripe_now` holds each subscription as
Stripe has it *now*, independently of the (possibly old) event delivered.
"""

import asyncio
import hashlib
import hmac
import json
import threading
import time
from types import SimpleNamespace
from uuid import uuid4

import asyncpg
import httpx
import pytest
import pytest_asyncio
import stripe
from app.auth import current_user
from app.rate_limit import limiter
from app.routers import billing as billing_router
from app.routers import jobs as jobs_router
from app.routers import series as series_router
from app.services import billing
from app.services import jobs as jobs_svc
from fastapi import FastAPI

pytestmark = pytest.mark.asyncio

WEBHOOK_SECRET = "whsec_" + "fixture-not-a-secret" * 2
P1 = 1_798_761_600  # 2027-01-01
P2 = 1_801_440_000  # 2027-02-01
P3 = 1_803_859_200  # 2027-03-01


@pytest.fixture(autouse=True)
def stripe_settings(monkeypatch):
    monkeypatch.setattr(
        billing,
        "get_settings",
        lambda: SimpleNamespace(
            stripe_secret_key="sk_test_" + "fixture",
            stripe_webhook_secret=WEBHOOK_SECRET,
            stripe_starter_price_id="price_starter_env",
            stripe_portal_configuration_id="",
            web_base_url="https://app.example",
            env="dev",
        ),
    )
    # One event loop per test: the slots must not remember the previous one.
    monkeypatch.setattr(billing, "_stripe_slots", asyncio.Semaphore(billing._STRIPE_SLOTS))


@pytest.fixture
def stripe_now(monkeypatch):
    """Subscriptions as Stripe returns them right now, by id."""
    current: dict[str, dict] = {}

    def retrieve(sub_id, expand=()):
        if sub_id not in current:
            raise stripe.InvalidRequestError(
                f"No such subscription: '{sub_id}'", "id", code="resource_missing"
            )
        return stripe.Subscription.construct_from(current[sub_id], "sk_test_fixture")

    def listed(*, customer, limit):
        """Like Stripe without a status filter: every subscription not canceled."""
        return SimpleNamespace(data=[
            SimpleNamespace(id=sub["id"], status=sub["status"]) for sub in current.values()
            if sub["customer"] == customer and sub["status"] != "canceled"
        ][:limit])

    monkeypatch.setattr(stripe.Subscription, "retrieve", retrieve)
    monkeypatch.setattr(stripe.Subscription, "list", listed)
    monkeypatch.setattr(
        stripe.Customer, "retrieve", lambda customer_id: SimpleNamespace(id=customer_id)
    )
    return current


def signed_payload(event_type: str, obj: dict, secret: str = WEBHOOK_SECRET) -> tuple[bytes, str]:
    payload = json.dumps(
        {
            "id": f"evt_{uuid4().hex}",
            "object": "event",
            "api_version": "2025-04-30.basil",
            "type": event_type,
            "data": {"object": obj},
        }
    ).encode()
    timestamp = int(time.time())
    digest = hmac.new(
        secret.encode(), f"{timestamp}.".encode() + payload, hashlib.sha256
    ).hexdigest()
    return payload, f"t={timestamp},v1={digest}"


def signed(event_type: str, obj: dict) -> stripe.Event:
    return billing.construct_event(*signed_payload(event_type, obj))


async def deliver(pool, event: stripe.Event) -> str:
    return await billing.process_webhook_event(pool, event)


def subscription(price: str, *, sub_id: str = "sub_1", status: str = "active",
                 start: int = P1, end: int = P2, user_id=None,
                 product: str = "prod_fixture") -> dict:
    """A subscription in the API version the code pins (2025-04-30.basil)."""
    return {
        "id": sub_id,
        "object": "subscription",
        "customer": "cus_fixture",
        "status": status,
        "cancel_at_period_end": False,
        "canceled_at": None,
        "metadata": {"user_id": str(user_id)} if user_id else {},
        "items": {
            "object": "list",
            "data": [
                {
                    "id": f"si_{sub_id}",
                    "object": "subscription_item",
                    "price": {"id": price, "object": "price", "product": product},
                    "current_period_start": start,
                    "current_period_end": end,
                }
            ],
        },
    }


def line(price: str, start: int, end: int, amount: int, product: str = "prod_fixture") -> dict:
    """An invoice line in the basil shape (price under pricing.price_details)."""
    return {
        "object": "line_item",
        "amount": amount,
        "period": {"start": start, "end": end},
        "pricing": {"type": "price_details",
                    "price_details": {"price": price, "product": product}},
    }


def invoice(invoice_id: str, reason: str, *lines: dict, sub_id: str = "sub_1") -> dict:
    return {
        "id": invoice_id,
        "object": "invoice",
        "billing_reason": reason,
        "parent": {"type": "subscription_details",
                   "subscription_details": {"subscription": sub_id}},
        "lines": {"object": "list", "has_more": False, "data": list(lines)},
    }


def checkout_completed(user_id, sub_id: str = "sub_1", **extra) -> stripe.Event:
    return signed("checkout.session.completed", {
        "id": f"cs_{uuid4().hex[:8]}", "object": "checkout.session",
        "client_reference_id": str(user_id), "customer": "cus_fixture",
        "subscription": sub_id, "metadata": {}, **extra,
    })


@pytest_asyncio.fixture
async def customer(db_pool):
    user_id = uuid4()
    async with db_pool.acquire() as conn:
        await conn.execute(
            "insert into auth.users (id, email) values ($1, 'buyer@example.com')", user_id
        )
        await conn.execute(
            "update profiles set stripe_customer_id = 'cus_fixture' where user_id = $1", user_id
        )
        await conn.execute(
            "update plan_definitions set stripe_price_id = 'price_starter' where code = 'starter'"
        )
        await conn.execute(
            """update plan_definitions set stripe_price_id = 'price_pro', is_active = true
                where code = 'pro'"""
        )
    return user_id


async def ledger(pool, user_id):
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "select delta, reason::text from credit_ledger where user_id = $1 order by id", user_id
        )
    return [(row["delta"], row["reason"]) for row in rows]


async def subscribed_on_starter(pool, customer, stripe_now):
    """Checkout, then the paid creation invoice: 12 clips for P1."""
    stripe_now["sub_1"] = subscription("price_starter")
    await deliver(pool, checkout_completed(customer))
    await deliver(pool, signed("invoice.paid", invoice(
        "in_1", "subscription_create", line("price_starter", P1, P2, 2900))))


async def test_checkout_links_the_subscription_and_credits_wait_for_payment(
    db_pool, customer, stripe_now
):
    stripe_now["sub_1"] = subscription("price_starter")
    event = checkout_completed(customer, payment_status="unpaid")
    # The SDK object has no .get(): handlers must not depend on dict behaviour.
    assert not hasattr(event["data"]["object"], "get")
    assert await deliver(db_pool, event) == "processed"
    assert await deliver(db_pool, event) == "duplicate"
    async def plan():
        async with db_pool.acquire() as conn:
            return dict(await conn.fetchrow(
                """select plan_code, status::text,
                          extract(epoch from current_period_start)::bigint as start,
                          extract(epoch from current_period_end)::bigint as end
                     from subscriptions where user_id = $1""",
                customer,
            ))

    # Neither plan nor credits for a checkout: a delayed payment (SEPA...) may still fail.
    # Stripe says "active" all along.
    assert await plan() == {
        "plan_code": "starter", "status": "incomplete", "start": P1, "end": P2}
    assert not (await billing.sync_account(db_pool, user_id=str(customer))).changed
    assert await ledger(db_pool, customer) == []
    async with db_pool.acquire() as conn:
        assert await jobs_svc._active_subscription(conn, str(customer)) is None

    paid = invoice("in_1", "subscription_create", line("price_starter", P1, P2, 2900))
    assert await deliver(db_pool, signed("invoice.paid", paid)) == "processed"
    assert await deliver(db_pool, signed("invoice.paid", paid)) == "processed"  # another event
    assert await ledger(db_pool, customer) == [(12, "subscription_grant")]
    assert (await plan())["status"] == "active"


async def test_a_free_first_month_still_credits_the_plan(db_pool, customer, stripe_now):
    """A 100 % promotion code: the invoice is paid at 0 and the plan is still granted."""
    stripe_now["sub_1"] = subscription("price_starter")
    await deliver(db_pool, checkout_completed(customer))
    await deliver(db_pool, signed("invoice.paid", invoice(
        "in_free", "subscription_create", line("price_starter", P1, P2, 0))))
    assert await ledger(db_pool, customer) == [(12, "subscription_grant")]


async def test_renewal_in_basil_shape_grants_the_next_period(db_pool, customer, stripe_now):
    await subscribed_on_starter(db_pool, customer, stripe_now)
    stripe_now["sub_1"] = subscription("price_starter", start=P2, end=P3)
    await deliver(db_pool, signed("invoice.paid", invoice(
        "in_2", "subscription_cycle", line("price_starter", P2, P3, 2900))))
    assert await ledger(db_pool, customer) == [
        (12, "subscription_grant"), (12, "subscription_renewal"),
    ]
    async with db_pool.acquire() as conn:
        end = await conn.fetchval(
            "select extract(epoch from current_period_end)::bigint from subscriptions"
        )
    assert end == P3


async def test_upgrade_paid_before_the_renewal_tops_the_period_up_once(
    db_pool, customer, stripe_now
):
    """Review F2: the period rolls at T0, Starter's renewal invoice is paid an hour
    later; an upgrade at T0 + 10 min must not end with 60 clips for P2."""
    await subscribed_on_starter(db_pool, customer, stripe_now)
    stripe_now["sub_1"] = subscription("price_pro", start=P2, end=P3)
    upgrade_at = P2 + 600
    await deliver(db_pool, signed("invoice.paid", invoice(
        "in_upgrade", "subscription_update",
        line("price_pro", upgrade_at, P3, 7600), line("price_starter", upgrade_at, P3, -2800))))
    await deliver(db_pool, signed("invoice.paid", invoice(
        "in_renewal", "subscription_cycle", line("price_starter", P2, P3, 2900))))
    assert await ledger(db_pool, customer) == [
        (12, "subscription_grant"), (36, "upgrade_grant"),
    ]
    async with db_pool.acquire() as conn:
        assert await conn.fetchval(
            "select credits_granted from subscription_period_credits where period_end = "
            "to_timestamp($1)", P3
        ) == 36


async def test_mid_period_upgrade_grants_the_difference_once(db_pool, customer, stripe_now):
    await subscribed_on_starter(db_pool, customer, stripe_now)
    stripe_now["sub_1"] = subscription("price_pro")
    upgrade = invoice("in_upgrade", "subscription_update",
                      line("price_starter", P1 + 86_400, P2, -2800),
                      line("price_pro", P1 + 86_400, P2, 7600))
    await deliver(db_pool, signed("invoice.paid", upgrade))
    await deliver(db_pool, signed("invoice.paid", upgrade))  # redelivered as a new event
    await deliver(db_pool, signed("customer.subscription.updated", subscription("price_pro")))
    assert await ledger(db_pool, customer) == [
        (12, "subscription_grant"), (24, "upgrade_grant"),
    ]
    async with db_pool.acquire() as conn:
        assert await conn.fetchval("select plan_code from subscriptions") == "pro"


async def test_pro_renewal_then_scheduled_downgrade(db_pool, customer, stripe_now):
    await subscribed_on_starter(db_pool, customer, stripe_now)
    await deliver(db_pool, signed("invoice.paid", invoice(
        "in_upgrade", "subscription_update", line("price_pro", P1 + 86_400, P2, 7600))))
    stripe_now["sub_1"] = subscription("price_pro", start=P2, end=P3)
    await deliver(db_pool, signed("invoice.paid", invoice(
        "in_2", "subscription_cycle", line("price_pro", P2, P3, 7900))))
    # The downgrade took effect at the period end: the next period renews on Starter.
    stripe_now["sub_1"] = subscription("price_starter", start=P3, end=P3 + 31 * 86_400)
    await deliver(db_pool, signed("invoice.paid", invoice(
        "in_3", "subscription_cycle", line("price_starter", P3, P3 + 31 * 86_400, 2900))))
    assert await ledger(db_pool, customer) == [
        (12, "subscription_grant"), (24, "upgrade_grant"),
        (36, "subscription_renewal"), (12, "subscription_renewal"),
    ]


async def test_an_account_goes_only_once_stripe_has_stopped_charging_it(
    db_pool, customer, stripe_now
):
    """Deleting the account, or the row alone, does not stop a subscription at Stripe."""
    await subscribed_on_starter(db_pool, customer, stripe_now)
    async with db_pool.acquire() as conn:
        for status in ("active", "past_due", "unpaid", "paused", "incomplete"):
            await conn.execute("update subscriptions set status = $1::text::subscription_status",
                               status)
            for deletion in ("delete from auth.users where id = $1",
                             "delete from subscriptions where user_id = $1"):
                with pytest.raises(asyncpg.RestrictViolationError, match="sub_1"):
                    await conn.execute(deletion, customer)
        assert await conn.fetchval("select count(*) from profiles where user_id = $1", customer)

    stripe_now["sub_1"] = subscription("price_starter", status="canceled")
    await deliver(db_pool, signed("customer.subscription.deleted", stripe_now["sub_1"]))
    async with db_pool.acquire() as conn:
        # A plan opened by hand, which Stripe does not know, holds nothing back.
        await conn.execute("insert into subscriptions (user_id, plan_code, status) "
                           "values ($1, 'pro', 'active')", customer)
        await conn.execute("delete from auth.users where id = $1", customer)
        assert await conn.fetchval("select count(*) from subscriptions") == 0


@pytest.mark.parametrize("order", [1, -1])
async def test_another_sale_on_the_invoice_does_not_hide_the_plan(
    db_pool, customer, stripe_now, order
):
    """A service whose period ends after the plan's, and a change made last month."""
    await subscribed_on_starter(db_pool, customer, stripe_now)
    stripe_now["sub_1"] = subscription("price_starter", start=P2, end=P3)
    lines = [
        line("price_service", P2, P3 + 86_400, 15_000), line("price_pro", P2 - 86_400, P2, 250),
        line("price_starter", P2, P3, 2900), line("price_service", P2, P3 + 86_400, 15_000),
    ]
    renewal = signed("invoice.paid", invoice("in_2", "subscription_cycle", *lines[::order]))
    assert await deliver(db_pool, renewal) == "processed"
    assert await ledger(db_pool, customer) == [
        (12, "subscription_grant"), (12, "subscription_renewal")]
    async with db_pool.acquire() as conn:
        assert await conn.fetchval(
            """select extract(epoch from period_end)::bigint from subscription_period_credits
                order by period_end desc limit 1"""
        ) == P3


async def test_the_plan_is_read_beyond_the_first_lines_of_an_invoice(
    db_pool, customer, stripe_now, monkeypatch
):
    """An event carries ten lines at most, and says that there are more."""
    stripe_now["sub_1"] = subscription("price_starter")
    lines = [line("price_service", P1, P1 + 60, 100) for _ in range(10)]
    lines.append(line("price_starter", P1, P2, 2900))
    first = invoice("in_1", "subscription_create", *lines[:10])
    first["lines"]["has_more"] = True
    monkeypatch.setattr(stripe.Invoice, "list_lines", lambda invoice_id, limit: SimpleNamespace(
        auto_paging_iter=lambda: iter(
            stripe.InvoiceLineItem.construct_from(each, "sk_test_fixture") for each in lines
        )
    ) if invoice_id == "in_1" else pytest.fail(invoice_id))
    assert await deliver(db_pool, signed("invoice.paid", first)) == "processed"
    assert await ledger(db_pool, customer) == [(12, "subscription_grant")]


async def test_a_late_creation_snapshot_cannot_undo_a_paid_checkout(
    db_pool, customer, stripe_now
):
    """Review F3: the 'incomplete' creation event arrives after the payment."""
    await subscribed_on_starter(db_pool, customer, stripe_now)
    await deliver(db_pool, signed(
        "customer.subscription.created", subscription("price_starter", status="incomplete")))
    async with db_pool.acquire() as conn:
        assert await conn.fetchval("select status::text from subscriptions") == "active"
        assert await jobs_svc._active_subscription(conn, str(customer)) is not None
        with pytest.raises(billing.BillingError) as refused:
            await billing.create_checkout_url(
                conn, user_id=str(customer), email=None, plan_code="starter"
            )
        assert refused.value.code == "subscription_exists"


async def test_a_late_update_cannot_resurrect_a_canceled_subscription(
    db_pool, customer, stripe_now
):
    await subscribed_on_starter(db_pool, customer, stripe_now)
    stripe_now["sub_1"] = {**subscription("price_starter", status="canceled"),
                           "canceled_at": P1 + 86_400}
    await deliver(db_pool, signed("customer.subscription.deleted", stripe_now["sub_1"]))
    await deliver(db_pool, signed("customer.subscription.updated", subscription("price_starter")))
    async with db_pool.acquire() as conn:
        assert await conn.fetchval("select status::text from subscriptions") == "canceled"
        assert await jobs_svc._active_subscription(conn, str(customer)) is None


async def test_an_unknown_price_is_recorded_without_blocking_anything(
    db_pool, customer, stripe_now
):
    """Review F6: a price the database does not know never loops or blocks."""
    await subscribed_on_starter(db_pool, customer, stripe_now)
    stripe_now["sub_1"] = subscription("price_unknown", start=P2, end=P3)
    updated = signed("customer.subscription.updated", stripe_now["sub_1"])
    assert await deliver(db_pool, updated) == "needs_attention"
    renewal = signed("invoice.paid", invoice(
        "in_2", "subscription_cycle", line("price_unknown", P2, P3, 7900)))
    assert await deliver(db_pool, renewal) == "needs_attention"
    async with db_pool.acquire() as conn:
        row = await conn.fetchrow(
            """select plan_code, extract(epoch from current_period_end)::bigint as end
                 from subscriptions"""
        )
        errors = await conn.fetch(
            "select error from stripe_events where event_id = any($1::text[])",
            [updated["id"], renewal["id"]],
        )
    # State still follows Stripe (new period), the plan is kept, both are flagged.
    assert dict(row) == {"plan_code": "starter", "end": P3}
    assert all("price_unknown" in record["error"] for record in errors)
    assert any("(prices: price_unknown)" in record["error"] for record in errors)
    assert await ledger(db_pool, customer) == [(12, "subscription_grant")]

    # Another customer's renewal is unaffected.
    other = uuid4()
    async with db_pool.acquire() as conn:
        await conn.execute(
            "insert into auth.users (id, email) values ($1, 'other@example.com')", other
        )
    stripe_now["sub_2"] = subscription("price_starter", sub_id="sub_2", user_id=other)
    await deliver(db_pool, signed("invoice.paid", invoice(
        "in_other", "subscription_create", line("price_starter", P1, P2, 2900), sub_id="sub_2")))
    assert await ledger(db_pool, other) == [(12, "subscription_grant")]


async def test_a_paid_event_on_an_unknown_price_is_credited_once_resent(
    db_pool, customer, stripe_now
):
    """A paid invoice we could not place stays open: fixing the price, then
    "Resend" in the Dashboard, opens the subscription and its credits, once."""
    async with db_pool.acquire() as conn:
        await conn.execute("update plan_definitions set stripe_price_id = null")
    stripe_now["sub_1"] = subscription("price_starter")
    paid = signed("invoice.paid", invoice(
        "in_1", "subscription_create", line("price_starter", P1, P2, 2900)))
    assert await deliver(db_pool, paid) == "needs_attention"
    assert await ledger(db_pool, customer) == []
    async with db_pool.acquire() as conn:
        stored = await conn.fetchrow("select processed_at, error from stripe_events")
        assert stored["processed_at"] is None and "price_starter" in stored["error"]
        await conn.execute(
            "update plan_definitions set stripe_price_id = 'price_starter' where code = 'starter'"
        )
    assert await deliver(db_pool, paid) == "processed"
    assert await deliver(db_pool, paid) == "duplicate"
    assert await ledger(db_pool, customer) == [(12, "subscription_grant")]
    async with db_pool.acquire() as conn:
        assert await jobs_svc._active_subscription(conn, str(customer)) is not None


async def test_a_payment_for_an_unknown_account_is_credited_once_linked(
    db_pool, customer, stripe_now
):
    async with db_pool.acquire() as conn:
        await conn.execute("update profiles set stripe_customer_id = null")
    stripe_now["sub_1"] = subscription("price_starter")
    paid = signed("invoice.paid", invoice(
        "in_1", "subscription_create", line("price_starter", P1, P2, 2900)))
    assert await deliver(db_pool, paid) == "needs_attention"
    async with db_pool.acquire() as conn:
        await conn.execute(
            "update profiles set stripe_customer_id = 'cus_fixture' where user_id = $1", customer
        )
    assert await deliver(db_pool, paid) == "processed"
    assert await ledger(db_pool, customer) == [(12, "subscription_grant")]


async def test_a_price_change_keeps_crediting_existing_subscribers(
    db_pool, customer, stripe_now
):
    """Stripe keeps billing them the previous price, which is no longer on sale:
    it still belongs to the plan's product."""
    await subscribed_on_starter(db_pool, customer, stripe_now)
    async with db_pool.acquire() as conn:
        await conn.execute(
            "update plan_definitions set stripe_price_id = 'price_new' where code = 'starter'"
        )
    stripe_now["sub_1"] = subscription(
        "price_starter", start=P2, end=P3, product="clipfactory_starter")
    renewal = signed("invoice.paid", invoice("in_2", "subscription_cycle", line(
        "price_starter", P2, P3, 2900, product="clipfactory_starter")))
    assert await deliver(db_pool, renewal) == "processed"
    assert await ledger(db_pool, customer) == [
        (12, "subscription_grant"), (12, "subscription_renewal"),
    ]


async def test_a_permanent_failure_is_kept_and_can_be_replayed(db_pool, customer, stripe_now):
    """Review F11: no 503 loop for three days, no silent loss."""
    event = checkout_completed(customer)  # Stripe does not know sub_1 (yet)
    assert await deliver(db_pool, event) == "failed"
    async with db_pool.acquire() as conn:
        stored = await conn.fetchrow(
            "select processed_at, error from stripe_events where event_id = $1", event["id"]
        )
    assert stored["processed_at"] is None and "InvalidRequestError" in stored["error"]
    # "Resend" from the Dashboard delivers the same event again: it is processed.
    stripe_now["sub_1"] = subscription("price_starter")
    assert await deliver(db_pool, event) == "processed"
    async with db_pool.acquire() as conn:
        assert await conn.fetchval(
            "select error is null and processed_at is not null from stripe_events "
            "where event_id = $1", event["id"]
        )


async def test_a_transient_failure_asks_stripe_to_retry(db_pool, customer, monkeypatch):
    def unreachable(_sub_id):
        raise stripe.APIConnectionError("Stripe is unreachable")

    monkeypatch.setattr(stripe.Subscription, "retrieve", unreachable)
    event = checkout_completed(customer)
    with pytest.raises(billing.WebhookRetry):
        await deliver(db_pool, event)
    async with db_pool.acquire() as conn:
        assert await conn.fetchval("select count(*) from stripe_events") == 0


async def test_simultaneous_deliveries_grant_once(db_pool, customer, stripe_now):
    await subscribed_on_starter(db_pool, customer, stripe_now)
    stripe_now["sub_1"] = subscription("price_starter", start=P2, end=P3)
    paid = invoice("in_2", "subscription_cycle", line("price_starter", P2, P3, 2900))
    outcomes = await asyncio.gather(
        deliver(db_pool, signed("invoice.paid", paid)),
        deliver(db_pool, signed("invoice.paid", paid)),
    )
    assert outcomes == ["processed", "processed"]
    assert await ledger(db_pool, customer) == [
        (12, "subscription_grant"), (12, "subscription_renewal"),
    ]


@pytest.mark.parametrize("reader", ["a message", "a visit"])
async def test_a_slow_reader_never_writes_over_a_newer_state(
    db_pool, customer, stripe_now, monkeypatch, reader
):
    """It reads an active plan at Stripe and hangs there. The plan ends, and a message says
    so. The slow reader must not have the last word."""
    await subscribed_on_starter(db_pool, customer, stripe_now)
    read = stripe.Subscription.retrieve
    slow_has_read, message_applied = threading.Event(), threading.Event()

    def retrieve(sub_id, **kwargs):
        state = read(sub_id, **kwargs)
        if not slow_has_read.is_set():
            slow_has_read.set()
            message_applied.wait(0.5)  # in vain when they take turns
        return state

    monkeypatch.setattr(stripe.Subscription, "retrieve", retrieve)
    slow = asyncio.create_task(
        billing.sync_account(db_pool, user_id=customer) if reader == "a visit"
        else deliver(db_pool, signed("customer.subscription.updated", stripe_now["sub_1"]))
    )
    assert await asyncio.to_thread(slow_has_read.wait, 5)
    stripe_now["sub_1"] = subscription("price_starter", status="canceled")
    await deliver(db_pool, signed("customer.subscription.deleted", stripe_now["sub_1"]))
    message_applied.set()
    await slow
    async with db_pool.acquire() as conn:
        assert await conn.fetchval("select status::text from subscriptions") == "canceled"


async def test_a_second_live_subscription_is_flagged(db_pool, customer, stripe_now):
    """Review F4: if two checkouts were paid anyway, a human is told to refund one."""
    await subscribed_on_starter(db_pool, customer, stripe_now)
    stripe_now["sub_2"] = subscription("price_starter", sub_id="sub_2")
    event = checkout_completed(customer, sub_id="sub_2")
    assert await deliver(db_pool, event) == "needs_attention"
    async with db_pool.acquire() as conn:
        error = await conn.fetchval(
            "select error from stripe_events where event_id = $1", event["id"]
        )
    assert "two live subscriptions" in error and "sub_1" in error and "sub_2" in error
    # Once a human canceled one of them, "Resend" closes the event.
    stripe_now["sub_2"] = subscription("price_starter", sub_id="sub_2", status="canceled")
    assert await deliver(db_pool, event) == "processed"


async def test_the_route_answers_400_503_and_200(db_pool, customer, stripe_now, monkeypatch):
    app = FastAPI()
    app.state.limiter = limiter
    app.include_router(billing_router.router)
    monkeypatch.setattr(billing_router, "get_pool", lambda: db_pool)
    monkeypatch.setattr(billing_router.analytics, "fire_and_forget", lambda call: call.close())
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://api.test") as client:
        payload, signature = signed_payload("checkout.session.completed", {
            "id": "cs_route", "object": "checkout.session",
            "client_reference_id": str(customer), "customer": "cus_fixture",
            "subscription": "sub_1", "metadata": {},
        })
        bad = await client.post("/stripe/webhook", content=payload,
                                headers={"stripe-signature": signature.replace("v1=", "v1=0")})
        assert bad.status_code == 400

        def unreachable(_sub_id):
            raise stripe.APIConnectionError("Stripe is unreachable")

        with monkeypatch.context() as patched:
            patched.setattr(stripe.Subscription, "retrieve", unreachable)
            retry = await client.post("/stripe/webhook", content=payload,
                                      headers={"stripe-signature": signature})
        assert retry.status_code == 503

        stripe_now["sub_1"] = subscription("price_starter")
        for _ in range(2):  # processed, then a duplicate
            ok = await client.post("/stripe/webhook", content=payload,
                                   headers={"stripe-signature": signature})
            assert ok.status_code == 200 and ok.json() == {"received": True}
    async with db_pool.acquire() as conn:
        assert await conn.fetchval("select count(*) from subscriptions") == 1


@pytest.mark.parametrize("secret", ["", "whsec_...", "whsec_TODO"])
async def test_nobody_pays_an_invoice_by_writing_that_it_is_paid(
    db_pool, customer, stripe_now, monkeypatch, secret
):
    """A secret that was never filled is known to all: no message can be told from Stripe's."""
    await subscribed_on_starter(db_pool, customer, stripe_now)
    settings = billing.get_settings()
    monkeypatch.setattr(billing, "get_settings", lambda: SimpleNamespace(
        **{**vars(settings), "stripe_webhook_secret": secret}))
    app = FastAPI()
    app.state.limiter = limiter
    app.include_router(billing_router.router)
    monkeypatch.setattr(billing_router, "get_pool", lambda: db_pool)
    monkeypatch.setattr(billing_router.analytics, "fire_and_forget", lambda call: call.close())
    payload, signature = signed_payload("invoice.paid", invoice(
        "in_written_by_hand", "subscription_cycle", line("price_starter", P2, P3, 2900)), secret)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://api.test"
    ) as client:
        answer = await client.post(
            "/stripe/webhook", content=payload, headers={"stripe-signature": signature})
    assert answer.status_code == 400
    assert await ledger(db_pool, customer) == [(12, "subscription_grant")]


@pytest.mark.parametrize("named_by", ["the checkout", "the subscription"])
async def test_a_payment_finds_its_account_without_the_customer_saved_on_the_profile(
    db_pool, customer, stripe_now, named_by
):
    """The profile may hold another Stripe customer: a deleted one is replaced."""
    async with db_pool.acquire() as conn:
        await conn.execute("update profiles set stripe_customer_id = 'cus_newer'")
    stripe_now["sub_1"] = subscription(
        "price_starter", user_id=customer if named_by == "the subscription" else None
    )
    await deliver(db_pool, checkout_completed(
        customer if named_by == "the checkout" else "not-an-account"
    ))
    async with db_pool.acquire() as conn:
        assert await conn.fetchval("select user_id from subscriptions") == customer


async def test_a_subscription_that_names_an_account_since_deleted_goes_to_its_customer(
    db_pool, customer, stripe_now
):
    """Its metadata keeps the account of the day it was bought; the Stripe customer is
    the one saved on a profile that exists."""
    stripe_now["sub_1"] = subscription("price_starter", user_id=uuid4())
    assert await deliver(db_pool, signed("invoice.paid", invoice(
        "in_1", "subscription_create", line("price_starter", P1, P2, 2900)))) == "processed"
    assert await ledger(db_pool, customer) == [(12, "subscription_grant")]


# ---------------- Refunds and disputes ----------------


@pytest.fixture
def payment(monkeypatch, stripe_now):
    """The card payment behind in_1, as Stripe has it right now."""
    now = SimpleNamespace(
        invoice={**invoice("in_1", "subscription_create", line("price_starter", P1, P2, 2900)),
                 "status": "paid"},
        amount=2900, refunded=0, disputes=[], canceled=[],
    )

    def invoice_payments(*, payment, expand, limit):
        assert payment["type"] == "payment_intent" and expand == ["data.invoice"]
        ours = payment["payment_intent"] == "pi_1"
        return SimpleNamespace(data=[SimpleNamespace(invoice=now.invoice)] if ours else [])

    def charge(charge_id):
        assert charge_id == "ch_1"
        return SimpleNamespace(amount=now.amount, amount_refunded=now.refunded)

    def cancel(sub_id):
        now.canceled.append(sub_id)
        stripe_now[sub_id] = {**stripe_now[sub_id], "status": "canceled"}
        return stripe.Subscription.construct_from(stripe_now[sub_id], "sk_test_fixture")

    monkeypatch.setattr(stripe.InvoicePayment, "list", invoice_payments)
    monkeypatch.setattr(stripe.Charge, "retrieve", charge)
    monkeypatch.setattr(stripe.Dispute, "list", lambda *, charge: SimpleNamespace(data=[
        SimpleNamespace(amount=amount, status=status) for amount, status in now.disputes]))
    monkeypatch.setattr(stripe.Subscription, "cancel", cancel)
    return now


def refund_event(payment_intent: str = "pi_1") -> stripe.Event:
    return signed("charge.refunded", {
        "id": "ch_1", "object": "charge", "payment_intent": payment_intent,
        "amount": 2900, "amount_refunded": 1})  # as of that event: never trusted


def dispute_event(step: str) -> stripe.Event:
    return signed(f"charge.dispute.{step}", {
        "id": "dp_1", "object": "dispute", "charge": "ch_1", "payment_intent": "pi_1"})


async def test_a_refund_takes_its_share_of_the_credits_back(
    db_pool, customer, stripe_now, payment
):
    await subscribed_on_starter(db_pool, customer, stripe_now)
    payment.refunded = 1000
    partial = refund_event()
    assert await deliver(db_pool, partial) == "processed"
    assert await deliver(db_pool, partial) == "duplicate"
    assert await ledger(db_pool, customer) == [
        (12, "subscription_grant"), (-4, "payment_reversed")]

    # The rest, twice, and the first event again from the Dashboard: 12 in all.
    payment.refunded = 2900
    for _ in range(3):
        assert await deliver(db_pool, refund_event()) == "processed"
    assert await ledger(db_pool, customer) == [
        (12, "subscription_grant"), (-4, "payment_reversed"), (-8, "payment_reversed")]

    # The invoice stays "paid" at Stripe: neither its webhook nor a visit credits it again.
    stripe_now["sub_1"] = {**stripe_now["sub_1"], "latest_invoice": payment.invoice}
    await deliver(db_pool, signed("invoice.paid", payment.invoice))
    await billing.sync_account(db_pool, user_id=str(customer))
    assert sum(delta for delta, _ in await ledger(db_pool, customer)) == 0


async def test_a_refund_that_arrives_before_the_payment_leaves_nothing(
    db_pool, customer, stripe_now, payment
):
    stripe_now["sub_1"] = subscription("price_starter")
    payment.refunded = 2900
    assert await deliver(db_pool, refund_event()) == "processed"
    assert await deliver(db_pool, signed("invoice.paid", payment.invoice)) == "processed"
    assert await ledger(db_pool, customer) == [
        (12, "subscription_grant"), (-12, "payment_reversed")]


async def test_a_refunded_upgrade_takes_back_what_it_brought(
    db_pool, customer, stripe_now, payment
):
    await subscribed_on_starter(db_pool, customer, stripe_now)
    stripe_now["sub_1"] = subscription("price_pro")
    payment.invoice = {**invoice("in_upgrade", "subscription_update",
                                 line("price_pro", P1 + 86_400, P2, 7600),
                                 line("price_starter", P1 + 86_400, P2, -2800)), "status": "paid"}
    await deliver(db_pool, signed("invoice.paid", payment.invoice))
    payment.amount = payment.refunded = 4800
    assert await deliver(db_pool, refund_event()) == "processed"
    assert await ledger(db_pool, customer) == [
        (12, "subscription_grant"), (24, "upgrade_grant"), (-24, "payment_reversed")]


@pytest.mark.parametrize("outcome", ["won", "lost"])
async def test_a_dispute_holds_the_credits_until_its_outcome(
    db_pool, customer, stripe_now, payment, outcome
):
    await subscribed_on_starter(db_pool, customer, stripe_now)
    held = [(12, "subscription_grant"), (-12, "payment_reversed")]
    payment.disputes = [(2900, "needs_response")]
    for step in ("created", "funds_withdrawn"):
        assert await deliver(db_pool, dispute_event(step)) == "processed"
        assert await ledger(db_pool, customer) == held
    assert payment.canceled == []

    payment.disputes = [(2900, outcome)]
    for step in ("closed", "funds_reinstated") if outcome == "won" else ("closed", "closed"):
        assert await deliver(db_pool, dispute_event(step)) == "processed"
    async with db_pool.acquire() as conn:
        plan = await jobs_svc._active_subscription(conn, str(customer))
    if outcome == "won":
        assert await ledger(db_pool, customer) == [*held, (12, "payment_reversed")]
        assert plan is not None and payment.canceled == []
    else:  # no further debit for someone whose bank takes them back
        assert await ledger(db_pool, customer) == held
        assert plan is None and payment.canceled == ["sub_1"]


async def test_a_dispute_under_review_still_holds_the_credits(
    db_pool, customer, stripe_now, payment
):
    """Our evidence is with the bank, and so is the money, until it decides."""
    await subscribed_on_starter(db_pool, customer, stripe_now)
    payment.disputes = [(2900, "needs_response")]
    assert await deliver(db_pool, dispute_event("created")) == "processed"
    payment.disputes = [(2900, "under_review")]
    assert await deliver(db_pool, dispute_event("funds_withdrawn")) == "processed"
    assert await ledger(db_pool, customer) == [
        (12, "subscription_grant"), (-12, "payment_reversed")]


async def test_a_dispute_born_lost_stops_the_plan_at_once(db_pool, customer, stripe_now, payment):
    """Cartes Bancaires disputes cannot be answered by a business in the SEPA area."""
    await subscribed_on_starter(db_pool, customer, stripe_now)
    payment.disputes = [(8700, "lost")]  # three months disputed on one of the payments
    assert await deliver(db_pool, dispute_event("created")) == "processed"
    assert await ledger(db_pool, customer) == [
        (12, "subscription_grant"), (-12, "payment_reversed")]
    async with db_pool.acquire() as conn:
        assert await conn.fetchval("select status::text from subscriptions") == "canceled"


async def test_an_inquiry_changes_nothing_until_the_money_leaves(
    db_pool, customer, stripe_now, payment
):
    await subscribed_on_starter(db_pool, customer, stripe_now)
    payment.disputes = [(2900, "warning_needs_response")]
    assert await deliver(db_pool, dispute_event("created")) == "processed"
    payment.disputes = [(2900, "warning_closed")]
    assert await deliver(db_pool, dispute_event("closed")) == "processed"
    assert await ledger(db_pool, customer) == [(12, "subscription_grant")]
    payment.disputes = [(2900, "needs_response")]
    assert await deliver(db_pool, dispute_event("funds_withdrawn")) == "processed"
    assert sum(delta for delta, _ in await ledger(db_pool, customer)) == 0


async def test_a_refund_we_cannot_place_is_left_to_a_person(
    db_pool, customer, stripe_now, payment
):
    await subscribed_on_starter(db_pool, customer, stripe_now)
    payment.refunded = 2900
    # Another sale of the same Stripe account: nothing to do.
    assert await deliver(db_pool, refund_event("pi_other")) == "processed"
    # Credits of a version that did not record the invoice behind them.
    async with db_pool.acquire() as conn:
        await conn.execute("update credit_ledger set stripe_invoice_id = null")
    event = refund_event()
    assert await deliver(db_pool, event) == "needs_attention"
    async with db_pool.acquire() as conn:
        assert "in_1" in await conn.fetchval(
            "select error from stripe_events where event_id = $1", event["id"])
    assert await ledger(db_pool, customer) == [(12, "subscription_grant")]


def paid_at_stripe(stripe_now, *, status: str = "active", invoice_status: str = "paid") -> dict:
    """A first month at Stripe, whose webhooks have not reached us. Returns its invoice."""
    first = {**invoice("in_1", "subscription_create", line("price_starter", P1, P2, 2900)),
             "status": invoice_status}
    stripe_now["sub_1"] = {**subscription("price_starter", status=status),
                           "latest_invoice": first}
    return first


async def test_a_payment_is_activated_before_its_webhook_and_only_once(
    db_pool, customer, stripe_now
):
    """The machine restarted while the customer paid: Stripe comes back in minutes or hours,
    the buyer is in front of the page now."""
    first = paid_at_stripe(stripe_now)
    account = await billing.sync_account(db_pool, user_id=str(customer))
    assert account.active and account.changed
    assert await ledger(db_pool, customer) == [(12, "subscription_grant")]
    async with db_pool.acquire() as conn:
        assert await jobs_svc._active_subscription(conn, str(customer)) is not None

    # The webhooks at last, and a page still asking, all at the same time.
    outcomes = await asyncio.gather(
        deliver(db_pool, signed("invoice.paid", first)),
        deliver(db_pool, checkout_completed(customer)),
        *(billing.sync_account(db_pool, user_id=str(customer)) for _ in range(6)),
    )
    assert outcomes[:2] == ["processed", "processed"]
    assert not any(account.changed for account in outcomes[2:])  # no page reloads for nothing
    assert await ledger(db_pool, customer) == [(12, "subscription_grant")]


async def test_nothing_is_activated_without_a_paid_invoice(db_pool, customer, stripe_now):
    assert not (await billing.sync_account(db_pool, user_id=str(customer))).active
    paid_at_stripe(stripe_now, status="incomplete", invoice_status="open")
    assert not (await billing.sync_account(db_pool, user_id=str(customer))).active
    paid_at_stripe(stripe_now, status="past_due", invoice_status="open")
    assert (await billing.sync_account(db_pool, user_id=str(customer))).active  # the page says so
    assert await ledger(db_pool, customer) == []


async def test_an_account_that_never_opened_checkout_asks_stripe_nothing(
    db_pool, customer, monkeypatch
):
    async with db_pool.acquire() as conn:
        await conn.execute("update profiles set stripe_customer_id = null")
    monkeypatch.setattr(stripe.Subscription, "list", lambda **_: pytest.fail("Stripe was called"))
    assert await billing.sync_account(db_pool, user_id=str(customer)) == (False, False)
    await billing.refresh_if_behind(db_pool, user_id=str(customer))


MONTH = 30 * 86_400


async def credited_by_the_previous_version(pool, user_id, reason: str, at: int) -> None:
    """A Starter month as it wrote it: minutes and their date, no invoice and no period."""
    async with pool.acquire() as conn:
        await conn.execute(
            """with paid as (
                 insert into subscriptions
                   (user_id, plan_code, status, stripe_subscription_id, stripe_customer_id)
                 values ($1, 'starter', 'active', 'sub_1', 'cus_fixture') returning id)
               insert into credit_ledger (user_id, delta, unit, reason, subscription_id, created_at)
               select $1, 300, 'minute', $2::credit_reason, id, to_timestamp($3) from paid""",
            user_id, reason, at,
        )


async def subscribed_until_a_minute_ago(pool, customer, stripe_now) -> int:
    """A first month paid and credited, over since a minute. Returns when it ended."""
    ended = int(time.time()) - 60
    stripe_now["sub_1"] = subscription("price_starter", start=ended - MONTH, end=ended)
    await deliver(pool, checkout_completed(customer))
    await deliver(pool, signed("invoice.paid", invoice(
        "in_1", "subscription_create", line("price_starter", ended - MONTH, ended, 2900))))
    assert await ledger(pool, customer) == [(12, "subscription_grant")]
    return ended


@pytest.mark.parametrize("lost", ["every message", "the payment alone"])
async def test_a_renewal_whose_webhook_is_lost_is_credited_when_the_subscriber_comes(
    db_pool, customer, stripe_now, monkeypatch, lost
):
    ended = await subscribed_until_a_minute_ago(db_pool, customer, stripe_now)
    renewed = subscription("price_starter", start=ended, end=ended + MONTH)
    stripe_now["sub_1"] = {
        **renewed,
        "latest_invoice": {**invoice("in_2", "subscription_cycle",
                                     line("price_starter", ended, ended + MONTH, 2900)),
                           "status": "paid"},
    }
    if lost == "the payment alone":  # the new month is known here, and not that it was paid
        await deliver(db_pool, signed("customer.subscription.updated", renewed))
    await billing.refresh_if_behind(db_pool, user_id=str(customer))
    both = [(12, "subscription_grant"), (12, "subscription_renewal")]
    assert await ledger(db_pool, customer) == both
    # In good standing: launching a video no longer waits for Stripe.
    monkeypatch.setattr(stripe.Subscription, "list", lambda **_: pytest.fail("Stripe was called"))
    await billing.refresh_if_behind(db_pool, user_id=str(customer))


@pytest.mark.parametrize(
    ("synced_first", "written"), [(True, 0), (False, 0), (True, -600)],
    ids=["synced first", "upgraded first", "by a clock ten minutes behind Stripe's"],
)
async def test_a_period_credited_by_the_previous_version_is_not_credited_again(
    db_pool, customer, stripe_now, synced_first, written
):
    """It wrote the grant and no period end anywhere, on the subscription either."""
    started = int(time.time()) - 5 * 86_400
    ended = started + MONTH
    await credited_by_the_previous_version(
        db_pool, customer, "subscription_grant", started + written
    )
    if synced_first:
        stripe_now["sub_1"] = {
            **subscription("price_starter", start=started, end=ended),
            "latest_invoice": {**invoice("in_1", "subscription_create",
                                         line("price_starter", started, ended, 2900)),
                               "status": "paid"},
        }
        await billing.refresh_if_behind(db_pool, user_id=str(customer))
        assert await ledger(db_pool, customer) == [(300, "subscription_grant")]

    stripe_now["sub_1"] = subscription("price_pro", start=started, end=ended)
    await deliver(db_pool, signed("invoice.paid", invoice(
        "in_2", "subscription_update", line("price_pro", started + 86_400, ended, 7600),
        line("price_starter", started + 86_400, ended, -2800))))
    stripe_now["sub_1"] = subscription("price_pro", start=ended, end=ended + MONTH)
    await deliver(db_pool, signed("invoice.paid", invoice(
        "in_3", "subscription_cycle", line("price_pro", ended, ended + MONTH, 7900))))
    assert await ledger(db_pool, customer) == [
        (300, "subscription_grant"), (24, "upgrade_grant"), (36, "subscription_renewal"),
    ]


@pytest.mark.parametrize("days_late", [0, 16, 29])
async def test_a_month_the_previous_version_credited_late_does_not_cost_the_next_one(
    db_pool, customer, stripe_now, days_late
):
    """It credited a renewal when its invoice was paid: weeks into the month after a card
    was retried. The month after, paid on time under this version, still brings its credits."""
    opened = int(time.time()) - 3600
    await credited_by_the_previous_version(
        db_pool, customer, "subscription_renewal", opened - MONTH + days_late * 86_400)
    stripe_now["sub_1"] = subscription("price_starter", start=opened, end=opened + MONTH)
    await deliver(db_pool, signed("invoice.paid", invoice(
        "in_2", "subscription_cycle", line("price_starter", opened, opened + MONTH, 2900))))
    assert await ledger(db_pool, customer) == [
        (300, "subscription_renewal"), (12, "subscription_renewal"),
    ]


async def test_an_upgrade_learned_after_the_renewal_counts_what_its_month_already_had(
    db_pool, customer, stripe_now
):
    """Its proration line starts at the upgrade, and the subscription has moved on to the next
    month: the credits given when the upgraded month opened are older than both."""
    await credited_by_the_previous_version(db_pool, customer, "subscription_grant", P1 + 60)
    upgraded = P1 + 19 * 86_400
    stripe_now["sub_1"] = subscription("price_pro", start=P2, end=P3)
    await deliver(db_pool, signed("invoice.paid", invoice(
        "in_2", "subscription_update", line("price_pro", upgraded, P2, 3160),
        line("price_starter", upgraded, P2, -1160))))
    assert await ledger(db_pool, customer) == [
        (300, "subscription_grant"), (24, "upgrade_grant"),
    ]


async def test_a_plan_ended_at_stripe_ends_here_without_its_webhook(
    db_pool, customer, stripe_now
):
    ended = await subscribed_until_a_minute_ago(db_pool, customer, stripe_now)
    stripe_now["sub_1"] = subscription(
        "price_starter", status="canceled", start=ended - MONTH, end=ended
    )
    await billing.refresh_if_behind(db_pool, user_id=str(customer))
    async with db_pool.acquire() as conn:
        assert await jobs_svc._active_subscription(conn, str(customer)) is None


@pytest.mark.parametrize("trouble", ["unreachable", "unknown_there"])
async def test_a_subscriber_is_never_dropped_on_a_doubt(
    db_pool, customer, stripe_now, monkeypatch, trouble
):
    """Stripe down, or a key that does not know this subscription: keep what is known here."""
    await subscribed_until_a_minute_ago(db_pool, customer, stripe_now)
    if trouble == "unreachable":
        def unreachable(**_):
            raise stripe.APIConnectionError("Stripe is unreachable")
        monkeypatch.setattr(stripe.Subscription, "list", unreachable)
    else:
        stripe_now.clear()
    await billing.refresh_if_behind(db_pool, user_id=str(customer))
    async with db_pool.acquire() as conn:
        assert await jobs_svc._active_subscription(conn, str(customer)) is not None


@pytest.mark.parametrize("path", ["/jobs", "/series"])
async def test_someone_who_paid_launches_a_video_before_the_webhook(
    db_pool, customer, stripe_now, monkeypatch, path
):
    """Paid, closed the tab, came back to a campaign: refused as a trial already used."""
    async with db_pool.acquire() as conn:
        campaign = str(await conn.fetchval(
            "insert into campaigns (user_id, name) values ($1, 'Podcast') returning id", customer
        ))
    app = FastAPI()
    app.state.limiter = limiter
    app.dependency_overrides[current_user] = lambda: SimpleNamespace(user_id=str(customer))
    for module in (jobs_router, series_router):
        app.include_router(module.router)
        monkeypatch.setattr(module, "get_pool", lambda: db_pool)
        monkeypatch.setattr(module.analytics, "fire_and_forget", lambda call: call.close())
    videos = [f"https://www.youtube.com/watch?v=videonumbe{n}" for n in (1, 2)]
    source = {"/jobs": {"source_url": videos[0]}, "/series": {"source_urls": videos}}[path]
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://api.test") as client:
        async def ask():
            return (await client.post(path, json={
                "campaign_id": campaign, "target_clip_count": 1, **source,
            })).status_code

        assert await ask() == 422  # nothing known here yet, nor at Stripe
        paid_at_stripe(stripe_now)
        assert await ask() == 201


async def test_a_stuck_stripe_leaves_the_other_pages_a_connection(db_pool, monkeypatch):
    """Twelve buyers in front of a slow Stripe held every connection: the site froze."""
    monkeypatch.setattr(billing, "_STRIPE_SLOT_WAIT_SECONDS", 0.2)
    answered = asyncio.Event()

    async def buyer():
        async with billing.stripe_connection(db_pool):
            await answered.wait()

    buyers = [asyncio.create_task(buyer()) for _ in range(12)]
    await asyncio.sleep(0.05)
    async with asyncio.timeout(1):
        assert await db_pool.fetchval("select 1") == 1
    await asyncio.sleep(0.3)
    answered.set()
    results = await asyncio.gather(*buyers, return_exceptions=True)
    assert [type(r) for r in results].count(TimeoutError) == 12 - billing._STRIPE_SLOTS
