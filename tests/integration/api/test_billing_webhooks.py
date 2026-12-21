"""Stripe webhooks on the real schema: signed payloads parsed by the locked SDK.

Every event goes through ``billing.construct_event`` (signature check, SDK
parsing), then through the same record-and-handle transaction as
``POST /stripe/webhook``. Only the Stripe API calls are replaced.
"""

import asyncio
import hashlib
import hmac
import json
import time
from types import SimpleNamespace
from uuid import uuid4

import pytest
import pytest_asyncio
import stripe
from app.services import billing

pytestmark = pytest.mark.asyncio

WEBHOOK_SECRET = "whsec_test_fixture_only"
PERIOD_START = 1_798_761_600  # 2027-01-01T00:00:00Z
PERIOD_END = 1_801_440_000  # 2027-02-01T00:00:00Z


@pytest.fixture(autouse=True)
def stripe_settings(monkeypatch):
    monkeypatch.setattr(
        billing,
        "get_settings",
        lambda: SimpleNamespace(
            stripe_secret_key="sk_test_fixture_only",
            stripe_webhook_secret=WEBHOOK_SECRET,
            stripe_starter_price_id="price_starter_env",
            web_base_url="https://app.example",
        ),
    )


def signed(event_type: str, obj: dict) -> stripe.Event:
    payload = json.dumps(
        {
            "id": f"evt_{uuid4().hex}",
            "object": "event",
            "api_version": "2025-04-30.basil",
            "type": event_type,
            "data": {"object": obj},
        }
    )
    timestamp = int(time.time())
    digest = hmac.new(
        WEBHOOK_SECRET.encode(), f"{timestamp}.{payload}".encode(), hashlib.sha256
    ).hexdigest()
    return billing.construct_event(payload.encode(), f"t={timestamp},v1={digest}")


async def deliver(pool, event: stripe.Event) -> bool:
    """What POST /stripe/webhook runs for one event: record, handle, mark."""
    async with pool.acquire() as conn, conn.transaction():
        if not await billing.record_event(conn, event):
            return False
        await billing.handle_event(conn, event)
        await conn.execute(
            "update stripe_events set processed_at = now() where event_id = $1", event["id"]
        )
    return True


def subscription(sub_id: str, customer: str, price: str, *, status: str = "active",
                 start: int = PERIOD_START, end: int = PERIOD_END) -> dict:
    """A subscription in the API version the code pins (2025-04-30.basil)."""
    return {
        "id": sub_id,
        "object": "subscription",
        "customer": customer,
        "status": status,
        "cancel_at_period_end": False,
        "canceled_at": None,
        "metadata": {},
        "items": {
            "object": "list",
            "data": [
                {
                    "id": f"si_{sub_id}",
                    "object": "subscription_item",
                    "price": {"id": price, "object": "price"},
                    "current_period_start": start,
                    "current_period_end": end,
                }
            ],
        },
    }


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


def retrieve_returns(monkeypatch, payload: dict) -> None:
    # A real SDK object, exactly what stripe.Subscription.retrieve returns.
    monkeypatch.setattr(
        stripe.Subscription,
        "retrieve",
        lambda _sub_id: stripe.Subscription.construct_from(payload, "sk_test_fixture_only"),
    )


async def ledger(pool, user_id):
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "select delta, reason::text from credit_ledger where user_id = $1 order by id", user_id
        )
    return [(row["delta"], row["reason"]) for row in rows]


async def test_checkout_completed_records_subscription_and_grants_once(
    db_pool, customer, monkeypatch
):
    retrieve_returns(monkeypatch, subscription("sub_1", "cus_fixture", "price_starter"))
    event = signed(
        "checkout.session.completed",
        {
            "id": "cs_1",
            "object": "checkout.session",
            "client_reference_id": str(customer),
            "customer": "cus_fixture",
            "subscription": "sub_1",
            "metadata": {},
        },
    )
    # The SDK object has no .get(): handlers must not depend on dict behaviour.
    assert not hasattr(event["data"]["object"], "get")

    assert await deliver(db_pool, event) is True
    assert await deliver(db_pool, event) is False  # replay of a committed event
    async with db_pool.acquire() as conn:
        row = await conn.fetchrow(
            """select plan_code, status::text,
                      extract(epoch from current_period_start)::bigint as start,
                      extract(epoch from current_period_end)::bigint as end
                 from subscriptions where user_id = $1""",
            customer,
        )
    # The period comes from the subscription item (basil shape), not a null.
    assert dict(row) == {
        "plan_code": "starter", "status": "active", "start": PERIOD_START, "end": PERIOD_END,
    }
    assert await ledger(db_pool, customer) == [(300, "subscription_grant")]


async def test_renewal_invoice_in_basil_shape_grants_the_next_period(
    db_pool, customer, monkeypatch
):
    retrieve_returns(monkeypatch, subscription("sub_1", "cus_fixture", "price_starter"))
    await deliver(db_pool, signed("checkout.session.completed", {
        "id": "cs_1", "object": "checkout.session", "client_reference_id": str(customer),
        "customer": "cus_fixture", "subscription": "sub_1", "metadata": {},
    }))
    next_end = PERIOD_END + 28 * 86_400
    retrieve_returns(monkeypatch, subscription(
        "sub_1", "cus_fixture", "price_starter", start=PERIOD_END, end=next_end,
    ))
    # Since 2025-03-31.basil an invoice names its subscription under parent.
    renewal = signed("invoice.paid", {
        "id": "in_2", "object": "invoice", "billing_reason": "subscription_cycle",
        "parent": {"type": "subscription_details",
                   "subscription_details": {"subscription": "sub_1"}},
    })
    assert await deliver(db_pool, renewal) is True
    assert await ledger(db_pool, customer) == [
        (300, "subscription_grant"), (300, "subscription_renewal"),
    ]
    async with db_pool.acquire() as conn:
        end = await conn.fetchval(
            "select extract(epoch from current_period_end)::bigint from subscriptions"
        )
    assert end == next_end


async def start_on_starter(pool, customer, monkeypatch):
    retrieve_returns(monkeypatch, subscription("sub_1", "cus_fixture", "price_starter"))
    await deliver(pool, signed("checkout.session.completed", {
        "id": "cs_1", "object": "checkout.session", "client_reference_id": str(customer),
        "customer": "cus_fixture", "subscription": "sub_1", "metadata": {},
    }))


def plan_switch(price: str, *, start: int = PERIOD_START, end: int = PERIOD_END):
    return signed(
        "customer.subscription.updated",
        subscription("sub_1", "cus_fixture", price, start=start, end=end),
    )


async def test_upgrade_to_pro_grants_the_difference_once_per_period(
    db_pool, customer, monkeypatch
):
    await start_on_starter(db_pool, customer, monkeypatch)
    assert await deliver(db_pool, plan_switch("price_pro")) is True
    expected = [(300, "subscription_grant"), (700, "upgrade_grant")]
    assert await ledger(db_pool, customer) == expected

    # Another update about the same subscription, then back and forth: nothing more.
    for price in ("price_pro", "price_starter", "price_pro"):
        assert await deliver(db_pool, plan_switch(price)) is True
    assert await ledger(db_pool, customer) == expected
    async with db_pool.acquire() as conn:
        assert await conn.fetchval("select plan_code from subscriptions") == "pro"


async def test_simultaneous_upgrade_events_grant_once(db_pool, customer, monkeypatch):
    await start_on_starter(db_pool, customer, monkeypatch)
    delivered = await asyncio.gather(
        deliver(db_pool, plan_switch("price_pro")), deliver(db_pool, plan_switch("price_pro"))
    )
    assert delivered == [True, True]
    assert await ledger(db_pool, customer) == [
        (300, "subscription_grant"), (700, "upgrade_grant"),
    ]


async def test_a_period_renewed_on_pro_is_never_topped_up(db_pool, customer, monkeypatch):
    await start_on_starter(db_pool, customer, monkeypatch)
    await deliver(db_pool, plan_switch("price_pro"))
    next_end = PERIOD_END + 28 * 86_400
    retrieve_returns(monkeypatch, subscription(
        "sub_1", "cus_fixture", "price_pro", start=PERIOD_END, end=next_end,
    ))
    await deliver(db_pool, signed("invoice.paid", {
        "id": "in_2", "object": "invoice", "billing_reason": "subscription_cycle",
        "parent": {"type": "subscription_details",
                   "subscription_details": {"subscription": "sub_1"}},
    }))
    for price in ("price_starter", "price_pro"):
        await deliver(db_pool, plan_switch(price, start=PERIOD_END, end=next_end))
    assert await ledger(db_pool, customer) == [
        (300, "subscription_grant"), (700, "upgrade_grant"), (1000, "subscription_renewal"),
    ]


async def test_downgrade_keeps_what_was_granted(db_pool, customer, monkeypatch):
    await start_on_starter(db_pool, customer, monkeypatch)
    await deliver(db_pool, plan_switch("price_pro"))
    await deliver(db_pool, plan_switch("price_starter"))
    assert await ledger(db_pool, customer) == [
        (300, "subscription_grant"), (700, "upgrade_grant"),
    ]
    async with db_pool.acquire() as conn:
        assert await conn.fetchval("select plan_code from subscriptions") == "starter"


async def test_upgrade_in_a_period_recorded_before_the_period_ledger(
    db_pool, customer, monkeypatch
):
    await start_on_starter(db_pool, customer, monkeypatch)
    async with db_pool.acquire() as conn:
        await conn.execute("delete from subscription_period_credits")
    await deliver(db_pool, plan_switch("price_pro"))
    # That period received the Starter grant: only the difference is added.
    assert await ledger(db_pool, customer) == [
        (300, "subscription_grant"), (700, "upgrade_grant"),
    ]
