"""Buying: the trial never blocks a checkout, and one account never pays twice."""

import asyncio
from types import SimpleNamespace
from uuid import uuid4

import pytest
import pytest_asyncio
from app.services import billing

pytestmark = pytest.mark.asyncio


class StripeCheckout:
    """Checkout sessions as Stripe keeps them: created open, expired on request."""

    def __init__(self) -> None:
        self.sessions: dict[str, dict] = {}
        self.customers = 0

    def create_customer(self, **_kwargs):
        self.customers += 1
        return SimpleNamespace(id=f"cus_{self.customers}")

    def create(self, **kwargs):
        session_id = f"cs_{len(self.sessions) + 1}"
        self.sessions[session_id] = {"status": "open", "customer": kwargs["customer"], **kwargs}
        return SimpleNamespace(id=session_id, url=f"https://checkout.stripe.test/{session_id}")

    def list(self, *, customer, status, limit):
        return SimpleNamespace(data=[
            SimpleNamespace(id=session_id)
            for session_id, session in self.sessions.items()
            if session["customer"] == customer and session["status"] == status
        ][:limit])

    def expire(self, session_id):
        if self.sessions[session_id]["status"] != "open":
            raise billing.stripe.InvalidRequestError(
                "Only Checkout Sessions with a status of open can be expired.", None
            )
        self.sessions[session_id]["status"] = "expired"
        return SimpleNamespace(id=session_id)

    def retrieve(self, session_id):
        return SimpleNamespace(id=session_id, status=self.sessions[session_id]["status"])

    def open_sessions(self):
        return [sid for sid, session in self.sessions.items() if session["status"] == "open"]


@pytest.fixture(autouse=True)
def stripe_checkout(monkeypatch):
    monkeypatch.setattr(billing, "get_settings", lambda: SimpleNamespace(
        stripe_secret_key="sk_test_" + "fixture", stripe_starter_price_id="price_starter_env",
        web_base_url="https://app.example",
    ))
    fake = StripeCheckout()
    monkeypatch.setattr(billing.stripe.Customer, "create", fake.create_customer)
    monkeypatch.setattr(billing.stripe.checkout.Session, "create", fake.create)
    monkeypatch.setattr(billing.stripe.checkout.Session, "list", fake.list)
    monkeypatch.setattr(billing.stripe.checkout.Session, "expire", fake.expire)
    monkeypatch.setattr(billing.stripe.checkout.Session, "retrieve", fake.retrieve)
    return fake


@pytest_asyncio.fixture
async def trial_buyer(db_pool):
    user_id = uuid4()
    async with db_pool.acquire() as conn:
        await conn.execute(
            """insert into auth.users (id, email, email_confirmed_at)
               values ($1, 'trial.buyer@tests.clipsfactory.app', now())""",
            user_id,
        )
        assert await conn.fetchval(
            "select count(*) from trial_entitlements where user_id = $1", user_id
        ) == 1
    return user_id


async def checkout(pool, user_id):
    async with pool.acquire() as conn:
        return await billing.create_checkout_url(
            conn, user_id=str(user_id), email=None, plan_code="starter"
        )


async def test_trial_account_can_buy_starter(db_pool, trial_buyer, stripe_checkout):
    assert await checkout(db_pool, trial_buyer) == "https://checkout.stripe.test/cs_1"
    session = stripe_checkout.sessions["cs_1"]
    assert session["client_reference_id"] == str(trial_buyer)
    assert session["metadata"] == {"user_id": str(trial_buyer), "plan_code": "starter"}
    async with db_pool.acquire() as conn:
        assert await conn.fetchval(
            "select stripe_customer_id from profiles where user_id = $1", trial_buyer
        ) == "cus_1"


async def test_a_new_checkout_closes_the_sessions_still_open(
    db_pool, trial_buyer, stripe_checkout
):
    """Review F4: a session left open in another tab can no longer be paid."""
    await checkout(db_pool, trial_buyer)
    await checkout(db_pool, trial_buyer)
    assert stripe_checkout.open_sessions() == ["cs_2"]
    assert stripe_checkout.sessions["cs_1"]["status"] == "expired"
    assert stripe_checkout.customers == 1


async def test_simultaneous_checkouts_leave_one_payable_session(
    db_pool, trial_buyer, stripe_checkout
):
    urls = await asyncio.gather(*(checkout(db_pool, trial_buyer) for _ in range(3)))
    assert len(set(urls)) == 3
    assert len(stripe_checkout.open_sessions()) == 1
    assert stripe_checkout.customers == 1


@pytest.mark.parametrize("status", ["active", "past_due", "unpaid", "paused", "incomplete"])
async def test_an_existing_subscription_sends_the_buyer_to_the_portal(
    db_pool, trial_buyer, stripe_checkout, status
):
    async with db_pool.acquire() as conn:
        await conn.execute(
            """insert into subscriptions (user_id, plan_code, status, stripe_subscription_id)
               values ($1, 'starter', $2, 'sub_existing')""",
            trial_buyer,
            status,
        )
    with pytest.raises(billing.BillingError) as refused:
        await checkout(db_pool, trial_buyer)
    assert refused.value.code == "subscription_exists"
    assert stripe_checkout.sessions == {}


async def test_an_old_incomplete_subscription_no_longer_blocks(
    db_pool, trial_buyer, stripe_checkout
):
    async with db_pool.acquire() as conn:
        await conn.execute(
            """insert into subscriptions
                 (user_id, plan_code, status, stripe_subscription_id, created_at)
               values ($1, 'starter', 'incomplete', 'sub_stale', now() - interval '2 days')""",
            trial_buyer,
        )
    assert await checkout(db_pool, trial_buyer) == "https://checkout.stripe.test/cs_1"


async def test_a_session_paid_in_another_tab_meanwhile_stops_the_new_checkout(
    db_pool, trial_buyer, stripe_checkout, monkeypatch
):
    await checkout(db_pool, trial_buyer)
    listed = stripe_checkout.list

    def list_then_pay(**kwargs):
        sessions = listed(**kwargs)
        stripe_checkout.sessions["cs_1"]["status"] = "complete"  # paid before the expiry
        return sessions

    monkeypatch.setattr(billing.stripe.checkout.Session, "list", list_then_pay)
    with pytest.raises(billing.BillingError) as refused:
        await checkout(db_pool, trial_buyer)
    assert refused.value.code == "subscription_exists"
    assert list(stripe_checkout.sessions) == ["cs_1"]


async def test_a_stripe_failure_keeps_the_new_customer(
    db_pool, trial_buyer, stripe_checkout, monkeypatch
):
    def unavailable(**_kwargs):
        raise billing.stripe.APIConnectionError("Stripe is unreachable")

    monkeypatch.setattr(billing.stripe.checkout.Session, "create", unavailable)
    with pytest.raises(billing.stripe.APIConnectionError):
        await checkout(db_pool, trial_buyer)
    async with db_pool.acquire() as conn:
        assert await conn.fetchval(
            "select stripe_customer_id from profiles where user_id = $1", trial_buyer
        ) == "cus_1"
    monkeypatch.setattr(billing.stripe.checkout.Session, "create", stripe_checkout.create)
    await checkout(db_pool, trial_buyer)
    assert stripe_checkout.customers == 1
