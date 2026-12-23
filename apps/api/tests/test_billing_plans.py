"""Paid-plan boundaries: never sell Pro at the Starter Stripe price."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import asyncpg
import pytest

from app.services import billing


class Connection:
    """Answers fetchrow with the next scripted row; transactions and locks are no-ops."""

    def __init__(self, rows: list[dict[str, Any] | None]) -> None:
        self.rows = rows

    async def fetchrow(self, *_args: object) -> dict[str, Any] | None:
        return self.rows.pop(0)

    async def execute(self, *_args: object) -> None:
        return None

    def transaction(self) -> Connection:
        return self

    async def __aenter__(self) -> Connection:
        return self

    async def __aexit__(self, *_args: object) -> None:
        return None


@pytest.fixture(autouse=True)
def stripe_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        billing,
        "get_settings",
        lambda: SimpleNamespace(
            stripe_secret_key="sk_test_placeholder",
            stripe_starter_price_id="price_starter",
            web_base_url="https://example.com",
            env="dev",
        ),
    )
    monkeypatch.setattr(
        billing.stripe.Customer, "retrieve", lambda customer_id: SimpleNamespace(id=customer_id)
    )


@pytest.mark.asyncio
async def test_pro_checkout_requires_its_own_active_price() -> None:
    # An active plan with no Stripe price must fail before customer creation.
    conn = Connection([{"stripe_price_id": None}])
    with pytest.raises(billing.BillingError) as exc:
        await billing.create_checkout_url(
            conn, user_id="user", email="person@example.com", plan_code="pro"  # type: ignore[arg-type]
        )
    assert exc.value.code == "plan_unavailable"
    assert not conn.rows


@pytest.mark.asyncio
async def test_existing_subscription_cannot_open_a_second_checkout() -> None:
    # Plan price, then the saved customer, then the live subscription found.
    conn = Connection(
        [{"stripe_price_id": "price_pro"}, {"stripe_customer_id": "cus_1"}, {"status": "active"}]
    )
    with pytest.raises(billing.BillingError) as exc:
        await billing.create_checkout_url(
            conn, user_id="user", email="person@example.com", plan_code="pro"  # type: ignore[arg-type]
        )
    assert exc.value.code == "subscription_exists"


@pytest.mark.asyncio
async def test_webhook_uses_billed_price_even_if_metadata_is_stale() -> None:
    conn = Connection([{"code": "pro"}])
    sub = {
        "items": {"data": [{"price": {"id": "price_pro"}}]},
        "metadata": {"plan_code": "starter"},
    }
    assert await billing._plan_code_for_subscription(conn, sub) == "pro"  # type: ignore[arg-type]


@pytest.mark.parametrize("error", [
    asyncpg.AdminShutdownError,  # the database restarts
    asyncpg.QueryCanceledError,  # statement timeout
    asyncpg.TooManyConnectionsError,
    asyncpg.LockNotAvailableError,
    asyncpg.InternalServerError,  # how the Supabase pooler reports a lost backend
])
def test_a_database_in_trouble_is_retried_by_stripe(error: type[Exception]) -> None:
    """Answering 200 here would leave a paying customer without credits."""
    assert issubclass(error, billing.TRANSIENT_ERRORS)


@pytest.mark.parametrize("error", [asyncpg.UniqueViolationError, KeyError, billing.BillingError])
def test_a_wrong_event_does_not_loop_for_three_days(error: type[Exception]) -> None:
    assert not issubclass(error, billing.TRANSIENT_ERRORS)


class CheckoutConnection(Connection):
    pass


@pytest.fixture
def created_sessions(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    sessions: list[dict[str, Any]] = []

    def create(**kwargs: Any) -> SimpleNamespace:
        sessions.append(kwargs)
        return SimpleNamespace(url="https://checkout.stripe.test/session")

    monkeypatch.setattr(billing.stripe.checkout.Session, "create", create)
    monkeypatch.setattr(
        billing.stripe.checkout.Session, "list", lambda **_kwargs: SimpleNamespace(data=[])
    )
    monkeypatch.setattr(
        billing.stripe.Subscription, "list", lambda **_kwargs: SimpleNamespace(data=[])
    )
    return sessions


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("locale", "sentence"),
    [
        ("fr", "J'accepte les [CGV](https://example.com/cgv). Je demande l'accès immédiat "
               "au service et je reconnais perdre mon droit de rétractation dès son exécution."),
        ("en", "I accept the [terms of sale](https://example.com/en/legal/sales). I ask for "
               "immediate access to the service and acknowledge that I lose my right of "
               "withdrawal once it starts."),
    ],
)
async def test_checkout_collects_consent_and_invoice_details(
    created_sessions: list[dict[str, Any]], locale: str, sentence: str
) -> None:
    # Plan price, then the saved customer, then no blocking subscription.
    conn = CheckoutConnection(
        [{"stripe_price_id": "price_starter"}, {"stripe_customer_id": "cus_existing"}, None]
    )
    url = await billing.create_checkout_url(
        conn, user_id="user", email="person@example.com", plan_code="starter",  # type: ignore[arg-type]
        locale=locale,
    )
    assert url == "https://checkout.stripe.test/session"
    [session] = created_sessions
    assert session["consent_collection"] == {"terms_of_service": "required"}
    assert session["custom_text"] == {"terms_of_service_acceptance": {"message": sentence}}
    assert session["billing_address_collection"] == "required"
    assert session["tax_id_collection"] == {"enabled": True}
    # What Checkout collects must land on the customer, hence on its invoices.
    assert session["customer_update"] == {"name": "auto", "address": "auto"}
    assert session["allow_promotion_codes"] is True
    assert session["locale"] == "auto"
    assert session["customer"] == "cus_existing"
    assert session["success_url"] == "https://example.com/app/billing?status=success"


@pytest.mark.asyncio
async def test_portal_uses_the_bootstrapped_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    sessions: list[dict[str, Any]] = []
    monkeypatch.setattr(
        billing.stripe.billing_portal.Session, "create",
        lambda **kwargs: sessions.append(kwargs) or SimpleNamespace(url="https://portal.test"),
    )
    for configuration in ("bpc_launch", ""):
        monkeypatch.setattr(billing, "get_settings", lambda c=configuration: SimpleNamespace(
            stripe_secret_key="sk_test_placeholder", web_base_url="https://example.com",
            stripe_portal_configuration_id=c,
        ))
        conn = Connection([{"stripe_customer_id": "cus_1"}])
        assert await billing.create_portal_url(conn, user_id="user") == "https://portal.test"  # type: ignore[arg-type]
    assert sessions[0]["configuration"] == "bpc_launch"
    assert "configuration" not in sessions[1]
