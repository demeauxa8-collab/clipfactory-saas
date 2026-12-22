"""Buying from the trial: the trial never blocks a checkout, a paid plan does."""

from types import SimpleNamespace
from uuid import uuid4

import pytest
from app.services import billing

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def stripe_stubs(monkeypatch):
    monkeypatch.setattr(billing, "get_settings", lambda: SimpleNamespace(
        stripe_secret_key="sk_test_fixture_only", stripe_starter_price_id="price_starter_env",
        web_base_url="https://app.example",
    ))
    monkeypatch.setattr(
        billing.stripe.Customer, "create", lambda **_kwargs: SimpleNamespace(id="cus_trial")
    )
    sessions = []

    def create(**kwargs):
        sessions.append(kwargs)
        return SimpleNamespace(url="https://checkout.stripe.test/s")

    monkeypatch.setattr(billing.stripe.checkout.Session, "create", create)
    return sessions


async def checkout(pool, user_id):
    async with pool.acquire() as conn:
        return await billing.create_checkout_url(
            conn, user_id=str(user_id), email=None, plan_code="starter"
        )


async def test_trial_account_can_buy_starter(db_pool, stripe_stubs):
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
    assert await checkout(db_pool, user_id) == "https://checkout.stripe.test/s"
    assert stripe_stubs[0]["client_reference_id"] == str(user_id)
    async with db_pool.acquire() as conn:
        assert await conn.fetchval(
            "select stripe_customer_id from profiles where user_id = $1", user_id
        ) == "cus_trial"


async def test_a_live_paid_subscription_still_goes_through_the_portal(db_pool, account):
    with pytest.raises(billing.BillingError) as refused:
        await checkout(db_pool, account[0])
    assert refused.value.code == "subscription_exists"
