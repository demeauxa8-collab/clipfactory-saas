"""ops/stripe/bootstrap.py against a simulated Stripe account (no network)."""

from __future__ import annotations

import importlib.util
import io
import stat
import sys
from pathlib import Path
from typing import Any

import pytest
import stripe

from app.services import billing

SCRIPT = Path(__file__).resolve().parents[3] / "ops" / "stripe" / "bootstrap.py"
spec = importlib.util.spec_from_file_location("stripe_bootstrap", SCRIPT)
assert spec and spec.loader
bootstrap = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = bootstrap  # dataclasses resolve annotations through sys.modules
spec.loader.exec_module(bootstrap)

# Built by concatenation so no scanner mistakes a fixture for a real key.
SECRET_KEY = "sk_test_" + "fixture-not-a-key"
SIGNING_SECRET = "whsec_" + "fixture-not-a-secret"
ENV = {
    "STRIPE_SECRET_KEY": SECRET_KEY,
    "API_BASE_URL": "https://api.example.com/",
    "WEB_BASE_URL": "https://www.example.com",
}


class FakeStripe:
    """The few StripeClient v1 calls the script makes, on in-memory objects."""

    def __init__(self) -> None:
        self.products: dict[str, dict[str, Any]] = {}
        self.prices: list[dict[str, Any]] = []
        self.configurations: list[dict[str, Any]] = []
        self.endpoints: list[dict[str, Any]] = []
        self.writes: list[str] = []
        fake = self

        class Products:
            def retrieve(self, product_id):
                if product_id not in fake.products:
                    raise stripe.InvalidRequestError(
                        "No such product", "id", code="resource_missing"
                    )
                return fake.products[product_id]

            def create(self, params):
                fake.writes.append("products.create")
                product = {"id": params["id"], "name": params["name"], "active": True}
                fake.products[params["id"]] = product
                return product

            def update(self, product_id, params):
                fake.writes.append("products.update")
                fake.products[product_id].update(params)
                return fake.products[product_id]

        class Prices:
            def list(self, params):
                keys = set(params["lookup_keys"])
                return {"data": [p for p in fake.prices if p["lookup_key"] in keys]}

            def create(self, params):
                fake.writes.append("prices.create")
                price = {
                    "id": f"price_{len(fake.prices) + 1}", "active": True,
                    "product": params["product"], "currency": params["currency"],
                    "unit_amount": params["unit_amount"], "recurring": params["recurring"],
                    "lookup_key": params["lookup_key"], "tax_behavior": params["tax_behavior"],
                }
                fake.prices.append(price)
                return price

            def update(self, price_id, params):
                fake.writes.append("prices.update")
                price = next(p for p in fake.prices if p["id"] == price_id)
                price.update(params)
                return price

        class Configurations:
            def list(self, params):
                return {"data": fake.configurations}

            def create(self, params):
                fake.writes.append("configurations.create")
                configuration = {"id": f"bpc_{len(fake.configurations) + 1}", **params}
                fake.configurations.append(configuration)
                return configuration

            def update(self, configuration_id, params):
                fake.writes.append("configurations.update")
                configuration = next(c for c in fake.configurations if c["id"] == configuration_id)
                configuration.update(params)
                return configuration

        class Endpoints:
            def list(self, params):
                return {"data": fake.endpoints}

            def create(self, params):
                fake.writes.append("endpoints.create")
                endpoint = {"id": f"we_{len(fake.endpoints) + 1}", "status": "enabled", **params}
                fake.endpoints.append(endpoint)
                return {**endpoint, "secret": SIGNING_SECRET}

            def update(self, endpoint_id, params):
                fake.writes.append("endpoints.update")
                endpoint = next(e for e in fake.endpoints if e["id"] == endpoint_id)
                endpoint.update(params)
                endpoint["status"] = "disabled" if params.get("disabled") else "enabled"
                return endpoint

        class Portal:
            configurations = Configurations()

        class V1:
            products = Products()
            prices = Prices()
            billing_portal = Portal()
            webhook_endpoints = Endpoints()

        self.v1 = V1()


def run(fake: FakeStripe, *args: str, environ: dict[str, str] | None = None):
    out = io.StringIO()
    keys: list[str] = []

    def factory(key: str) -> FakeStripe:
        keys.append(key)
        return fake

    code = bootstrap.main(list(args), environ=environ or ENV, client_factory=factory, out=out)
    return code, out.getvalue(), keys


def test_fresh_account_gets_plans_portal_and_webhook():
    fake = FakeStripe()
    code, out, keys = run(fake)
    assert code == 0 and keys == [SECRET_KEY]

    assert {p["lookup_key"]: (p["unit_amount"], p["currency"], p["recurring"]["interval"],
                              p["product"], p["tax_behavior"]) for p in fake.prices} == {
        "clipfactory_starter_monthly_eur": (2900, "eur", "month", "clipfactory_starter",
                                            "inclusive"),
        "clipfactory_pro_monthly_eur": (7900, "eur", "month", "clipfactory_pro", "inclusive"),
    }

    [portal] = fake.configurations
    features = portal["features"]
    # Pro is closed by default: no plan switch in the portal (review F6).
    assert features["subscription_update"] == {"enabled": False}
    assert features["subscription_cancel"]["mode"] == "at_period_end"
    assert features["invoice_history"] == {"enabled": True}
    assert portal["default_return_url"] == "https://www.example.com/app/billing"
    assert portal["business_profile"] == {  # the two French pages, for customers in France
        "terms_of_service_url": "https://www.example.com/cgv",
        "privacy_policy_url": "https://www.example.com/confidentialite",
    }

    [endpoint] = fake.endpoints
    assert endpoint["url"] == "https://api.example.com/stripe/webhook"
    assert endpoint["enabled_events"] == sorted(billing.HANDLED_EVENT_TYPES)
    assert endpoint["api_version"] == billing.STRIPE_API_VERSION

    assert "STRIPE_STARTER_PRICE_ID=price_1" in out
    assert "STRIPE_PORTAL_CONFIGURATION_ID=bpc_1" in out
    assert "stripe_price_id = 'price_2' where code = 'pro'" in out
    assert "is_active = true" not in out.replace("set is_active = true\n", "")
    assert "Pro stays closed" in out
    assert "Developers > Webhooks > we_1" in out
    assert SECRET_KEY not in out and SIGNING_SECRET not in out


def test_sell_pro_puts_both_plans_in_the_portal():
    fake = FakeStripe()
    code, out, _ = run(fake, "--sell-pro")
    assert code == 0
    switch = fake.configurations[0]["features"]["subscription_update"]
    assert switch["enabled"] is True
    assert switch["products"] == [
        {"product": "clipfactory_starter", "prices": ["price_1"]},
        {"product": "clipfactory_pro", "prices": ["price_2"]},
    ]
    assert switch["proration_behavior"] == "always_invoice"
    assert switch["schedule_at_period_end"] == {"conditions": [{"type": "decreasing_item_amount"}]}
    assert "update public.plan_definitions set is_active = true where code = 'pro';" in out


def test_second_run_writes_nothing_but_the_portal_sync():
    fake = FakeStripe()
    run(fake)
    fake.writes.clear()
    code, out, _ = run(fake)
    assert code == 0
    # The portal configuration is re-sent as is; nothing else changes.
    assert fake.writes == ["configurations.update"]
    assert len(fake.prices) == 2 and len(fake.endpoints) == 1 and len(fake.configurations) == 1
    assert "STRIPE_WEBHOOK_SECRET: unchanged (endpoint we_1)" in out


def test_dry_run_reads_only():
    fake = FakeStripe()
    code, out, _ = run(fake, "--dry-run")
    assert code == 0 and fake.writes == []
    assert "would create price clipfactory_starter_monthly_eur" in out
    assert "would create webhook endpoint https://api.example.com/stripe/webhook" in out


def test_live_key_runs_the_same_steps_once_confirmed(capsys):
    test_fake, live_fake = FakeStripe(), FakeStripe()
    run(test_fake)
    live_key = "sk_live_" + "fixture-not-a-key"
    live_env = {**ENV, "STRIPE_SECRET_KEY": live_key}
    assert run(live_fake, environ=live_env)[0] == 1  # no --live: nothing written
    assert live_fake.writes == [] and "--live" in capsys.readouterr().err
    assert run(live_fake, "--dry-run", environ=live_env)[0] == 0  # reading is fine
    code, out, _ = run(live_fake, "--live", environ=live_env)
    assert code == 0 and out.startswith("Stripe live mode")
    assert live_fake.writes == test_fake.writes
    assert live_key not in out


def test_price_with_a_wrong_amount_is_never_replaced(capsys):
    fake = FakeStripe()
    fake.prices.append({
        "id": "price_old", "active": True, "product": "clipfactory_starter", "currency": "eur",
        "unit_amount": 1900, "recurring": {"interval": "month"},
        "lookup_key": "clipfactory_starter_monthly_eur",
    })
    code, _, _ = run(fake)
    assert code == 1
    assert "price_old" in capsys.readouterr().err
    assert "prices.create" not in fake.writes and "prices.update" not in fake.writes
    assert [p["id"] for p in fake.prices] == ["price_old"]


def test_webhook_on_another_api_version_must_be_recreated(capsys):
    fake = FakeStripe()
    fake.endpoints.append({
        "id": "we_old", "url": "https://api.example.com/stripe/webhook", "status": "enabled",
        "api_version": "2024-06-20", "enabled_events": ["checkout.session.completed"],
    })
    assert run(fake)[0] == 1
    assert "we_old" in capsys.readouterr().err
    assert "endpoints.update" not in fake.writes


def test_webhook_events_are_realigned_and_reenabled():
    fake = FakeStripe()
    fake.endpoints.append({
        "id": "we_1", "url": "https://api.example.com/stripe/webhook", "status": "disabled",
        "api_version": billing.STRIPE_API_VERSION, "enabled_events": ["*"],
    })
    code, _, _ = run(fake)
    assert code == 0
    assert fake.endpoints[0]["enabled_events"] == sorted(billing.HANDLED_EVENT_TYPES)
    assert fake.endpoints[0]["status"] == "enabled"


def test_signing_secret_goes_to_a_private_file_only(tmp_path):
    target = tmp_path / "whsec"
    code, out, _ = run(FakeStripe(), "--webhook-secret-file", str(target))
    assert code == 0 and SIGNING_SECRET not in out
    assert target.read_text() == SIGNING_SECRET + "\n"
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    # Never overwritten.
    assert run(FakeStripe(), "--webhook-secret-file", str(target))[0] == 1


def test_signing_secret_is_never_written_inside_the_repository(capsys):
    inside = bootstrap.REPO_ROOT / "apps" / "api" / ".whsec-should-not-exist"
    fake = FakeStripe()
    assert run(fake, "--webhook-secret-file", str(inside))[0] == 1
    assert "inside the repository" in capsys.readouterr().err
    assert fake.writes == [] and not inside.exists()


def test_an_endpoint_left_on_an_old_address_is_reported():
    fake = FakeStripe()
    fake.endpoints.append({
        "id": "we_old", "url": "https://old-api.example.com/stripe/webhook", "status": "enabled",
        "api_version": billing.STRIPE_API_VERSION, "enabled_events": ["*"],
        "description": bootstrap.WEBHOOK_DESCRIPTION,
    })
    code, out, _ = run(fake)
    assert code == 0
    assert "we_old" in out and "still receives events" in out
    assert len(fake.endpoints) == 2  # reported, never touched


@pytest.mark.parametrize(
    ("environ", "code"),
    [
        ({**ENV, "STRIPE_SECRET_KEY": ""}, 2),
        ({**ENV, "STRIPE_SECRET_KEY": "pk_test_publishable"}, 1),
        ({**ENV, "API_BASE_URL": "http://api.example.com"}, 1),
    ],
)
def test_refuses_to_start_without_a_usable_configuration(environ, code):
    fake = FakeStripe()
    assert run(fake, environ=environ)[0] == code
    assert fake.writes == []


SUBSCRIBED_EVENTS = [
    ("checkout.session.completed", {"id": "cs_1", "subscription": "sub_1"}),
    ("invoice.paid", {"id": "in_1", "parent": {
        "type": "subscription_details", "subscription_details": {"subscription": "sub_1"}}}),
    ("customer.subscription.created", {"id": "sub_1"}),
    ("customer.subscription.updated", {"id": "sub_1"}),
    ("customer.subscription.deleted", {"id": "sub_1"}),
]


# Money going back: these name a payment, and Stripe finds its invoice.
MONEY_BACK_EVENTS = [
    "charge.refunded",
    "charge.dispute.created",
    "charge.dispute.funds_withdrawn",
    "charge.dispute.funds_reinstated",
    "charge.dispute.closed",
]


def test_the_subscribed_events_are_exactly_the_handled_ones():
    subscribed = [*(event for event, _ in SUBSCRIBED_EVENTS), *MONEY_BACK_EVENTS]
    assert sorted(subscribed) == sorted(billing.HANDLED_EVENT_TYPES)


@pytest.mark.parametrize(("event_type", "obj"), SUBSCRIBED_EVENTS)
def test_every_subscribed_event_names_its_subscription(event_type, obj):
    assert billing._subscription_id_of(event_type, obj) == "sub_1"


@pytest.mark.asyncio
async def test_other_events_are_ignored_without_calling_stripe(monkeypatch):
    def unexpected(*_args):
        raise AssertionError("an ignored event must not reach Stripe")

    monkeypatch.setattr(billing.stripe.Subscription, "retrieve", unexpected)
    ignored = {"type": "customer.created", "data": {"object": {"id": "cus_1"}}}
    assert await billing.handle_event(None, ignored) is None  # type: ignore[arg-type]
