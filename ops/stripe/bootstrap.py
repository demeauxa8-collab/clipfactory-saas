#!/usr/bin/env python3
"""Set up ClipFactory's Stripe account: plans, customer portal, webhook endpoint.

Run by hand, as often as needed: every step finds what already exists and
creates or updates only what differs. It behaves the same in test and live
mode (the mode is the one of STRIPE_SECRET_KEY) and never prints a secret.

    STRIPE_SECRET_KEY=sk_test_... \\
    API_BASE_URL=https://api.example.com WEB_BASE_URL=https://www.example.com \\
    apps/api/.venv/bin/python ops/stripe/bootstrap.py [--dry-run] [--sell-pro] [--live] \\
      [--webhook-secret-file PATH]

1. Products clipfactory_starter and clipfactory_pro, with monthly EUR prices
   (29 EUR and 79 EUR, VAT included) found again by lookup key.
2. A customer portal configuration: cancellation at the end of the period,
   invoice history, payment method and billing details. With --sell-pro only,
   switching between Starter and Pro (an upgrade applies at once with a
   prorated invoice, a downgrade at the end of the period): Pro is never sold
   through the portal while it is closed in the app.
3. The webhook endpoint ${API_BASE_URL}/stripe/webhook, subscribed to exactly
   the events the API handles, on the Stripe API version the API pins.
4. The identifiers to report into the API environment and plan_definitions.

Stripe shows a webhook signing secret once, when the endpoint is created. The
script writes it only to --webhook-secret-file (created with mode 0600, never
overwritten, never inside this repository); otherwise reveal it in the Dashboard.
A live key also needs --live, so a test run can never write to live by mistake.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TextIO

import stripe

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "apps" / "api"))
from app.services.billing import HANDLED_EVENT_TYPES, STRIPE_API_VERSION


@dataclass(frozen=True)
class Plan:
    code: str
    name: str
    unit_amount: int  # euro cents, VAT included

    @property
    def product_id(self) -> str:
        return f"clipfactory_{self.code}"

    @property
    def lookup_key(self) -> str:
        return f"clipfactory_{self.code}_monthly_eur"


PLANS = (
    Plan("starter", "ClipFactory Starter", 2900),
    Plan("pro", "ClipFactory Pro", 7900),
)
PORTAL_MARKER = ("clipfactory_portal", "v1")
WEBHOOK_PATH = "/stripe/webhook"
WEBHOOK_DESCRIPTION = "ClipFactory API (ops/stripe/bootstrap.py)"
REPO_ROOT = Path(__file__).resolve().parents[2]


class BootstrapError(RuntimeError):
    """Something exists in Stripe that this script must not overwrite."""


def stripe_mode(secret_key: str) -> str:
    if secret_key.startswith(("sk_test_", "rk_test_")):
        return "test"
    if secret_key.startswith(("sk_live_", "rk_live_")):
        return "live"
    raise BootstrapError("STRIPE_SECRET_KEY is not a Stripe secret or restricted key.")


def _get(obj: Any, key: str, default: Any = None) -> Any:
    """Field of a Stripe object or of a plain dict (Stripe objects have no .get)."""
    try:
        return obj[key]
    except (KeyError, TypeError):
        return default


class Bootstrap:
    def __init__(self, client: Any, *, api_base_url: str, web_base_url: str,
                 dry_run: bool, out: TextIO, sell_pro: bool = False) -> None:
        self.stripe = client.v1
        self.api_base_url = api_base_url
        self.web_base_url = web_base_url
        self.dry_run = dry_run
        self.out = out
        self.sell_pro = sell_pro

    def say(self, line: str) -> None:
        print(line, file=self.out)

    def act(self, description: str, call: Callable[[], Any]) -> Any:
        if self.dry_run:
            self.say(f"  would {description}")
            return None
        result = call()
        self.say(f"  {description}: {_get(result, 'id')}")
        return result

    # -- 1. Catalog -------------------------------------------------------------

    def ensure_product(self, plan: Plan) -> str:
        try:
            product = self.stripe.products.retrieve(plan.product_id)
        except stripe.InvalidRequestError as exc:
            if exc.code != "resource_missing":
                raise
            product = None
        if product is None:
            self.act(f"create product {plan.product_id}", lambda: self.stripe.products.create(
                params={"id": plan.product_id, "name": plan.name,
                        "metadata": {"clipfactory_plan": plan.code}}
            ))
        elif _get(product, "name") != plan.name or not _get(product, "active"):
            self.act(f"update product {plan.product_id}", lambda: self.stripe.products.update(
                plan.product_id, params={"name": plan.name, "active": True}
            ))
        else:
            self.say(f"  product {plan.product_id}: ok")
        return plan.product_id

    def ensure_price(self, plan: Plan, product_id: str) -> str | None:
        found = _get(self.stripe.prices.list(
            params={"lookup_keys": [plan.lookup_key], "limit": 1}
        ), "data") or []
        if not found:
            created = self.act(f"create price {plan.lookup_key}", lambda: self.stripe.prices.create(
                params={
                    "product": product_id,
                    "currency": "eur",
                    "unit_amount": plan.unit_amount,
                    "recurring": {"interval": "month"},
                    "tax_behavior": "inclusive",
                    "lookup_key": plan.lookup_key,
                    "nickname": f"{plan.name} monthly",
                    "metadata": {"clipfactory_plan": plan.code},
                }
            ))
            return _get(created, "id")
        price = found[0]
        actual = (_get(price, "unit_amount"), _get(price, "currency"),
                  _get(_get(price, "recurring"), "interval"), _get(price, "product"))
        expected = (plan.unit_amount, "eur", "month", product_id)
        if actual != expected:
            raise BootstrapError(
                f"price {_get(price, 'id')} holds lookup key {plan.lookup_key} but is "
                f"{actual}, expected {expected}. Prices cannot change amount: move the "
                "lookup key to a correct price in the Dashboard, then run again."
            )
        if not _get(price, "active"):
            self.act(f"reactivate price {plan.lookup_key}", lambda: self.stripe.prices.update(
                _get(price, "id"), params={"active": True}
            ))
        else:
            self.say(f"  price {plan.lookup_key}: ok")
        return _get(price, "id")

    # -- 2. Customer portal -----------------------------------------------------

    def portal_params(self, catalog: Mapping[str, tuple[str, str | None]]) -> dict[str, Any]:
        key, value = PORTAL_MARKER
        return {
            "name": "ClipFactory",
            "business_profile": {
                "privacy_policy_url": f"{self.web_base_url}/confidentialite",
                "terms_of_service_url": f"{self.web_base_url}/cgv",
            },
            "default_return_url": f"{self.web_base_url}/app/billing",
            "features": {
                "customer_update": {
                    "enabled": True,
                    "allowed_updates": ["email", "name", "address", "tax_id"],
                },
                "invoice_history": {"enabled": True},
                "payment_method_update": {"enabled": True},
                "subscription_cancel": {
                    "enabled": True, "mode": "at_period_end", "proration_behavior": "none",
                },
                "subscription_update": self.plan_switch_params(catalog),
            },
            "metadata": {key: value},
        }

    def plan_switch_params(self, catalog: Mapping[str, tuple[str, str | None]]) -> dict[str, Any]:
        if not self.sell_pro:
            # One plan on sale: nothing to switch to. Pro stays out of the portal
            # until it opens in the app (plan_definitions.is_active).
            return {"enabled": False}
        return {
            "enabled": True,
            "default_allowed_updates": ["price"],
            "products": [
                {"product": product_id, "prices": [price_id]}
                for product_id, price_id in catalog.values()
            ],
            # Upgrades are charged now with a prorated invoice, credited when it is
            # paid; downgrades wait for the end of the paid period.
            "proration_behavior": "always_invoice",
            "schedule_at_period_end": {
                "conditions": [{"type": "decreasing_item_amount"}],
            },
        }

    def ensure_portal(self, catalog: Mapping[str, tuple[str, str | None]]) -> str | None:
        key, value = PORTAL_MARKER
        if any(price_id is None for _, price_id in catalog.values()):
            self.say("  would create or update the portal configuration once prices exist")
            return None
        params = self.portal_params(catalog)
        listed = _get(self.stripe.billing_portal.configurations.list(params={"limit": 100}),
                      "data") or []
        ours = next((c for c in listed if _get(_get(c, "metadata"), key) == value), None)
        if ours is None:
            created = self.act("create portal configuration", lambda: (
                self.stripe.billing_portal.configurations.create(params=params)
            ))
            return _get(created, "id")
        self.act("update portal configuration", lambda: (
            self.stripe.billing_portal.configurations.update(_get(ours, "id"), params=params)
        ))
        return _get(ours, "id")

    # -- 3. Webhook endpoint ----------------------------------------------------

    def ensure_webhook(self) -> tuple[str | None, str | None]:
        """Returns (endpoint id, signing secret if the endpoint was just created)."""
        url = f"{self.api_base_url}{WEBHOOK_PATH}"
        events = sorted(HANDLED_EVENT_TYPES)
        listed = _get(self.stripe.webhook_endpoints.list(params={"limit": 100}), "data") or []
        existing = next((e for e in listed if _get(e, "url") == url), None)
        for other in listed:
            if _get(other, "description") == WEBHOOK_DESCRIPTION and _get(other, "url") != url:
                self.say(
                    f"  warning: endpoint {_get(other, 'id')} ({_get(other, 'url')}) was set up "
                    "by this script for another API address and still receives events: "
                    "disable it in the Dashboard if that address is gone"
                )
        if existing is None:
            created = self.act(f"create webhook endpoint {url}", lambda: (
                self.stripe.webhook_endpoints.create(params={
                    "url": url,
                    "enabled_events": events,
                    "api_version": STRIPE_API_VERSION,
                    "description": WEBHOOK_DESCRIPTION,
                })
            ))
            return _get(created, "id"), _get(created, "secret")
        endpoint_id = _get(existing, "id")
        if _get(existing, "api_version") != STRIPE_API_VERSION:
            raise BootstrapError(
                f"webhook endpoint {endpoint_id} sends API version "
                f"{_get(existing, 'api_version') or 'account default'}; the API reads "
                f"{STRIPE_API_VERSION}. An endpoint's version cannot change: delete it in "
                "the Dashboard (Developers > Webhooks) and run again to recreate it."
            )
        if sorted(_get(existing, "enabled_events") or []) != events or (
            _get(existing, "status") != "enabled"
        ):
            self.act(f"update webhook endpoint {url}", lambda: (
                self.stripe.webhook_endpoints.update(
                    endpoint_id, params={"enabled_events": events, "disabled": False}
                )
            ))
        else:
            self.say(f"  webhook endpoint {url}: ok")
        return endpoint_id, None


def _write_secret(path: Path, secret: str) -> None:
    # O_EXCL: never overwrite; 0600: readable by the operator only.
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as handle:
        handle.write(secret + "\n")


def _https_base(value: str, name: str) -> str:
    base = value.strip().rstrip("/")
    if not base.startswith("https://"):
        raise BootstrapError(f"{name} must be an https:// URL (got {base or 'nothing'}).")
    return base


def main(
    argv: list[str] | None = None,
    *,
    environ: Mapping[str, str] = os.environ,
    client_factory: Callable[[str], Any] | None = None,
    out: TextIO = sys.stdout,
) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="read only, write nothing")
    parser.add_argument("--api-base-url", default=environ.get("API_BASE_URL", ""))
    parser.add_argument("--web-base-url", default=environ.get("WEB_BASE_URL", ""))
    parser.add_argument("--webhook-secret-file", type=Path,
                        help="where to write a new endpoint's signing secret (mode 0600)")
    parser.add_argument("--sell-pro", action="store_true",
                        help="let customers switch between Starter and Pro in the portal")
    parser.add_argument("--live", action="store_true",
                        help="confirm that a live key is meant to write to live mode")
    args = parser.parse_args(argv)

    secret_key = environ.get("STRIPE_SECRET_KEY", "")
    if not secret_key:
        print("STRIPE_SECRET_KEY is not set.", file=sys.stderr)
        return 2
    try:
        mode = stripe_mode(secret_key)
        api_base_url = _https_base(args.api_base_url, "API_BASE_URL")
        web_base_url = _https_base(args.web_base_url, "WEB_BASE_URL")
        if mode == "live" and not args.dry_run and not args.live:
            raise BootstrapError("STRIPE_SECRET_KEY is a live key: add --live to write to live.")
        if args.webhook_secret_file is not None:
            target = args.webhook_secret_file.expanduser().resolve()
            if target.is_relative_to(REPO_ROOT):
                raise BootstrapError(
                    f"{args.webhook_secret_file} is inside the repository, which is public: "
                    "write the signing secret elsewhere."
                )
            if target.exists():
                raise BootstrapError(f"{args.webhook_secret_file} exists; it is never overwritten.")
        factory = client_factory or (
            lambda key: stripe.StripeClient(key, stripe_version=STRIPE_API_VERSION)
        )
        run = Bootstrap(factory(secret_key), api_base_url=api_base_url,
                        web_base_url=web_base_url, dry_run=args.dry_run, out=out,
                        sell_pro=args.sell_pro)
        run.say(f"Stripe {mode} mode, API version {STRIPE_API_VERSION}"
                + (" - dry run, nothing is written" if args.dry_run else ""))

        run.say("1. Plans")
        catalog = {}
        for plan in PLANS:
            product_id = run.ensure_product(plan)
            catalog[plan.code] = (product_id, run.ensure_price(plan, product_id))
        run.say("2. Customer portal")
        portal_id = run.ensure_portal(catalog)
        run.say("3. Webhook endpoint")
        endpoint_id, signing_secret = run.ensure_webhook()
    except BootstrapError as exc:
        print(f"Stopped: {exc}", file=sys.stderr)
        return 1

    if signing_secret and args.webhook_secret_file is not None:
        _write_secret(args.webhook_secret_file, signing_secret)
        secret_line = f"written to {args.webhook_secret_file} (mode 0600)"
    elif signing_secret:
        secret_line = f"reveal it in the Dashboard: Developers > Webhooks > {endpoint_id}"
    else:
        secret_line = f"unchanged (endpoint {endpoint_id or 'not created yet'})"

    pending = "<created on a real run>"
    starter_price = catalog["starter"][1] or pending
    pro_price = catalog["pro"][1] or pending
    run.say("")
    run.say("Report these values (none of them is a secret):")
    run.say("  API environment (apps/api/.env):")
    run.say(f"    STRIPE_STARTER_PRICE_ID={starter_price}")
    run.say(f"    STRIPE_PORTAL_CONFIGURATION_ID={portal_id or pending}")
    run.say(f"    STRIPE_WEBHOOK_SECRET: {secret_line}")
    run.say("  Database (Supabase SQL editor):")
    run.say(f"    update public.plan_definitions set stripe_price_id = '{starter_price}'"
            " where code = 'starter';")
    run.say(f"    update public.plan_definitions set stripe_price_id = '{pro_price}'"
            " where code = 'pro';")
    if args.sell_pro:
        run.say("    -- Pro is in the portal now: open it in the app as well.")
        run.say("    update public.plan_definitions set is_active = true where code = 'pro';")
    else:
        run.say("    -- Pro stays closed (not in the portal). To open it, set is_active = true")
        run.say("    -- for 'pro' and run this script again with --sell-pro.")
    run.say("  Stripe Dashboard, once per mode:")
    run.say(f"    Settings > Public details > Terms of service: {web_base_url}/cgv"
            " (Checkout refuses consent collection without it)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
