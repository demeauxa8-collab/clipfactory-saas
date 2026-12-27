"""Stripe payload shapes: the pinned API version (basil) and the older one."""

from datetime import UTC, datetime

from app.services.billing import invoice_subscription_id, subscription_period

START, END = 1_798_761_600, 1_801_440_000


def at(ts: int) -> datetime:
    return datetime.fromtimestamp(ts, tz=UTC)


def test_period_is_read_from_the_item_since_basil():
    sub = {"items": {"data": [{"current_period_start": START, "current_period_end": END}]}}
    assert subscription_period(sub) == (at(START), at(END))


def test_period_on_the_subscription_still_wins_for_older_payloads():
    sub = {
        "current_period_start": START,
        "current_period_end": END,
        "items": {"data": [{"current_period_start": 1, "current_period_end": 2}]},
    }
    assert subscription_period(sub) == (at(START), at(END))


def test_missing_period_stays_unknown():
    assert subscription_period({"items": {"data": []}}) == (None, None)
    assert subscription_period({}) == (None, None)


def test_invoice_subscription_in_both_shapes():
    basil = {"parent": {"type": "subscription_details",
                        "subscription_details": {"subscription": "sub_basil"}}}
    assert invoice_subscription_id(basil) == "sub_basil"
    assert invoice_subscription_id({"subscription": "sub_legacy"}) == "sub_legacy"
    expanded = {"parent": {"type": "subscription_details",
                           "subscription_details": {"subscription": {"id": "sub_x"}}}}
    assert invoice_subscription_id(expanded) == "sub_x"


def test_invoice_from_a_quote_has_no_subscription():
    quote = {"parent": {"type": "quote_details", "quote_details": {"quote": "qt_1"}}}
    assert invoice_subscription_id(quote) is None
    assert invoice_subscription_id({}) is None
