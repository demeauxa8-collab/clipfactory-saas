"""Buying: the trial never blocks a checkout, and one account never pays twice."""

import asyncio
import time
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
        self.gone: dict[str, str] = {}  # customers Stripe lost: "deleted" or "missing"
        self.subscriptions: list[tuple[str, str]] = []  # (customer, status)

    def create_customer(self, **_kwargs):
        self.customers += 1
        return SimpleNamespace(id=f"cus_{self.customers}")

    def retrieve_customer(self, customer_id):
        if self.gone.get(customer_id) == "missing":
            raise billing.stripe.InvalidRequestError(
                f"No such customer: '{customer_id}'", "id", code="resource_missing"
            )
        return SimpleNamespace(id=customer_id, deleted=customer_id in self.gone)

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

    def list_subscriptions(self, *, customer, limit):
        """Like Stripe without a status filter: every subscription not canceled."""
        return SimpleNamespace(data=[
            SimpleNamespace(status=status)
            for owner, status in self.subscriptions
            if owner == customer and status != "canceled"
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
        web_base_url="https://app.example", env="dev",
    ))
    fake = StripeCheckout()
    monkeypatch.setattr(billing.stripe.Customer, "create", fake.create_customer)
    monkeypatch.setattr(billing.stripe.Customer, "retrieve", fake.retrieve_customer)
    monkeypatch.setattr(billing.stripe.Subscription, "list", fake.list_subscriptions)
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
    assert session["payment_method_types"] == ["card"]
    async with db_pool.acquire() as conn:
        assert await conn.fetchval(
            "select stripe_customer_id from profiles where user_id = $1", trial_buyer
        ) == "cus_1"


@pytest.mark.parametrize("deleted", ["before", "meanwhile"])
async def test_a_deleted_account_can_no_longer_buy(
    db_pool, trial_buyer, stripe_checkout, monkeypatch, deleted
):
    """Its token stays valid for up to an hour, and nobody would own what it pays for."""
    async def delete_account():
        async with db_pool.acquire() as conn:
            await conn.execute("delete from auth.users where id = $1", trial_buyer)

    async def stripe_call(call, *args, **kwargs):
        if call == stripe_checkout.create_customer:
            await delete_account()
        return call(*args, **kwargs)

    if deleted == "before":
        await delete_account()
    else:
        monkeypatch.setattr(billing, "_stripe", stripe_call)
    with pytest.raises(billing.BillingError) as refused:
        await checkout(db_pool, trial_buyer)
    assert refused.value.code == "account_not_found"
    assert stripe_checkout.sessions == {}
    assert stripe_checkout.customers == (0 if deleted == "before" else 1)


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
    db_pool, trial_buyer, stripe_checkout, monkeypatch
):
    def slowly(**kwargs):  # long enough for the others to look for open sessions meanwhile
        time.sleep(0.1)
        return stripe_checkout.create(**kwargs)

    monkeypatch.setattr(billing.stripe.checkout.Session, "create", slowly)
    urls = await asyncio.gather(*(checkout(db_pool, trial_buyer) for _ in range(3)))
    assert len(set(urls)) == 3
    assert len(stripe_checkout.open_sessions()) == 1
    assert stripe_checkout.customers == 1


@pytest.mark.parametrize("status", ["active", "past_due", "unpaid", "paused"])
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


async def test_a_refused_card_can_be_tried_again(db_pool, trial_buyer, stripe_checkout):
    """A refused card leaves an incomplete subscription on the session. The buyer comes back,
    clicks again and was told "you already have a subscription" for a day."""
    await checkout(db_pool, trial_buyer)
    async with db_pool.acquire() as conn:
        await conn.execute(
            """insert into subscriptions (user_id, plan_code, status, stripe_subscription_id)
               values ($1, 'starter', 'incomplete', 'sub_refused')""",
            trial_buyer,
        )
    stripe_checkout.subscriptions.append(("cus_1", "incomplete"))
    assert await checkout(db_pool, trial_buyer) == "https://checkout.stripe.test/cs_2"
    # The first page is closed: the refused attempt can no longer be paid as well.
    assert stripe_checkout.open_sessions() == ["cs_2"]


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
    assert refused.value.code == "payment_received"
    assert list(stripe_checkout.sessions) == ["cs_1"]


async def test_a_payment_whose_webhook_is_late_cannot_be_made_twice(
    db_pool, trial_buyer, stripe_checkout
):
    """The buyer paid, our webhook is late (Mac asleep, Stripe retrying), and the
    database still says "no plan": Stripe already holds the subscription."""
    await checkout(db_pool, trial_buyer)
    stripe_checkout.sessions["cs_1"]["status"] = "complete"
    stripe_checkout.subscriptions.append(("cus_1", "active"))
    with pytest.raises(billing.BillingError) as refused:
        await checkout(db_pool, trial_buyer)
    assert refused.value.code == "payment_received"
    assert list(stripe_checkout.sessions) == ["cs_1"]


@pytest.mark.parametrize("status", ["unpaid", "paused"])
async def test_a_subscription_to_settle_at_stripe_is_not_told_as_a_payment(
    db_pool, trial_buyer, stripe_checkout, status
):
    """Unknown here, but "payment received" would leave the buyer waiting for nothing."""
    await checkout(db_pool, trial_buyer)
    stripe_checkout.sessions["cs_1"]["status"] = "complete"
    stripe_checkout.subscriptions.append(("cus_1", status))
    with pytest.raises(billing.BillingError) as refused:
        await checkout(db_pool, trial_buyer)
    assert refused.value.code == "subscription_exists"


async def test_a_former_customer_can_subscribe_again(db_pool, trial_buyer, stripe_checkout):
    await checkout(db_pool, trial_buyer)
    stripe_checkout.sessions["cs_1"]["status"] = "complete"
    stripe_checkout.subscriptions.append(("cus_1", "canceled"))
    assert await checkout(db_pool, trial_buyer) == "https://checkout.stripe.test/cs_2"


@pytest.mark.parametrize("kind", ["sk", "rk"])  # a secret key, and a restricted one
async def test_a_test_key_in_production_sells_to_admins_only(
    db_pool, trial_buyer, stripe_checkout, monkeypatch, kind
):
    """With a test key, the card 4242... would buy real credits on the public site."""
    def settings(key):
        return lambda: SimpleNamespace(
            stripe_secret_key=key, stripe_starter_price_id="price_starter_env",
            web_base_url="https://app.example", env="prod",
        )

    monkeypatch.setattr(billing, "get_settings", settings(f"{kind}_test_" + "fixture"))
    with pytest.raises(billing.BillingError) as refused:
        await checkout(db_pool, trial_buyer)
    assert refused.value.code == "plan_unavailable"
    assert stripe_checkout.sessions == {} and stripe_checkout.customers == 0

    async with db_pool.acquire() as conn:
        await conn.execute(
            "update profiles set is_admin = true where user_id = $1", trial_buyer
        )
    assert await checkout(db_pool, trial_buyer) == "https://checkout.stripe.test/cs_1"

    async with db_pool.acquire() as conn:
        await conn.execute(
            "update profiles set is_admin = false where user_id = $1", trial_buyer
        )
    monkeypatch.setattr(billing, "get_settings", settings(f"{kind}_live_" + "fixture"))
    assert await checkout(db_pool, trial_buyer) == "https://checkout.stripe.test/cs_2"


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


@pytest.mark.parametrize("why", ["missing", "deleted"])
async def test_a_customer_stripe_no_longer_has_is_replaced(
    db_pool, trial_buyer, stripe_checkout, why
):
    """Created with the test key before the live one, or deleted in the Dashboard: the
    account could never buy again."""
    await checkout(db_pool, trial_buyer)
    stripe_checkout.gone["cus_1"] = why
    await checkout(db_pool, trial_buyer)
    assert stripe_checkout.sessions["cs_2"]["customer"] == "cus_2"
    async with db_pool.acquire() as conn:
        assert await conn.fetchval(
            "select stripe_customer_id from profiles where user_id = $1", trial_buyer
        ) == "cus_2"
