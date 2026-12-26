"""The switch from minutes to clips, on accounts as the previous version left them."""

from pathlib import Path
from uuid import uuid4

import asyncpg
import pytest
from app.services import billing, credits
from apply_schema import play_migrations
from test_billing_webhooks import (  # noqa: F401
    P1,
    P2,
    P3,
    customer,
    deliver,
    invoice,
    line,
    payment,
    refund_event,
    signed,
    stripe_now,
    stripe_settings,
    subscription,
)

DB = Path(__file__).resolve().parents[3] / "db"
SWITCH = [
    DB / "migrations/20261223180000_credit_reason_clip_conversion.sql",
    DB / "migrations/20261223180100_plans_in_clips.sql",
]
WAY_BACK = [DB / "rollbacks/20261223180100_plans_in_clips.sql"]

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.parametrize("db_pool", [SWITCH[0].name], indirect=True),
]


async def run(pool, files):
    async with pool.acquire() as conn:
        await play_migrations(conn, files)


async def account(pool, *grants, confirmed=False):
    """An account with these ledger lines, in the unit of the moment."""
    user_id = uuid4()
    async with pool.acquire() as conn:
        await conn.execute(
            """insert into auth.users (id, email, email_confirmed_at)
               values ($1, $2, case when $3 then now() end)""",
            user_id, f"{user_id.hex[:12]}@tests.clipsfactory.app", confirmed,
        )
        for delta in grants:
            await conn.execute(
                """insert into credit_ledger (user_id, delta, reason)
                   values ($1, $2, 'manual_adjustment')""",
                user_id, delta,
            )
    return user_id


async def job(pool, user_id, status, *, minutes=0, charged=None, silent="0 minutes"):
    async with pool.acquire() as conn:
        # The updated_at trigger would stamp the present time over the past one.
        await conn.execute("alter table jobs disable trigger trg_jobs_updated_at")
        job_id = await conn.fetchval(
            """insert into jobs (user_id, source_url, target_clip_count, credits_estimated,
                                 credits_charged, status, updated_at)
               values ($1, 'https://youtu.be/test', 3, 1, $2, $3, now() - $4::text::interval)
               returning id""",
            user_id, charged, status, silent,
        )
        await conn.execute("alter table jobs enable trigger trg_jobs_updated_at")
        if minutes:
            await conn.execute(
                """insert into credit_ledger (user_id, delta, reason, job_id)
                   values ($1, $2, 'job_debit', $3)""",
                user_id, -minutes, job_id,
            )
    return job_id


async def balance(pool, user_id):
    async with pool.acquire() as conn:
        return await credits.get_balance(conn, str(user_id))


async def lines(pool, user_id):
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "select delta, unit, reason::text from credit_ledger where user_id = $1 order by id",
            user_id,
        )
    return [tuple(row) for row in rows]


async def everything(pool):
    """Every row the switch may write, to compare before and after."""
    tables = ("credit_ledger", "jobs", "subscription_period_credits", "plan_definitions")
    async with pool.acquire() as conn:
        return {
            table: await conn.fetchval(
                f"select coalesce(jsonb_agg(to_jsonb(t) order by to_jsonb(t)::text), '[]')::text"
                f"  from {table} t"
            )
            for table in tables
        }


async def test_balances_are_converted_in_the_customer_s_favour(db_pool):
    expected = {
        # minutes: clips, 25 for one, rounded up
        0: 0, 1: 1, 15: 1, 25: 1, 26: 2, 299: 12, 300: 12, 315: 13, 1000: 40,
        # what is owed after a refund: rounded up too, towards zero
        -10: 0, -25: -1, -105: -4,
    }
    accounts = {minutes: await account(db_pool, 40, minutes - 40) for minutes in expected}
    untouched = await account(db_pool)
    await run(db_pool, SWITCH)
    assert {m: await balance(db_pool, user) for m, user in accounts.items()} == expected
    assert await lines(db_pool, untouched) == []
    # The past stays readable: each line keeps its unit, and the account changes unit once.
    assert await lines(db_pool, accounts[300]) == [
        (40, "minute", "manual_adjustment"), (260, "minute", "manual_adjustment"),
        (-300, "minute", "clip_conversion"), (12, "clip", "clip_conversion"),
    ]


async def test_running_it_again_changes_nothing(db_pool):
    before = await account(db_pool, 300)
    await job(db_pool, before, "completed", minutes=45, charged=45)
    await run(db_pool, SWITCH)
    after = await account(db_pool, confirmed=True)
    assert await lines(db_pool, after) == [(1, "clip", "trial_grant")]
    async with db_pool.acquire() as conn:
        # The founder chose a larger trial and another Starter meanwhile.
        await conn.execute(
            """update plan_definitions
                  set credits_per_period = case code when 'trial' then 3 else 15 end
                where code in ('trial', 'starter')"""
        )
    state = await everything(db_pool)
    await run(db_pool, SWITCH)
    assert await everything(db_pool) == state


async def test_an_account_is_converted_once_whatever_runs(db_pool):
    """The file finds that it has already run. Whatever else is played, the ledger refuses."""
    converted = await account(db_pool, 300)
    await run(db_pool, SWITCH)
    async with db_pool.acquire() as conn:
        for delta, unit in ((-300, "minute"), (12, "clip")):
            with pytest.raises(asyncpg.UniqueViolationError):
                await conn.execute(
                    """insert into credit_ledger (user_id, delta, unit, reason)
                       values ($1, $2, $3, 'clip_conversion')""",
                    converted, delta, unit,
                )
    assert await balance(db_pool, converted) == 12


async def test_plans_give_clips(db_pool):
    await run(db_pool, SWITCH)
    async with db_pool.acquire() as conn:
        plans = await conn.fetch("select code, credits_per_period from plan_definitions")
    assert dict(map(tuple, plans)) == {"trial": 1, "starter": 12, "pro": 36}


async def test_nothing_is_converted_while_a_video_is_being_made(db_pool):
    user_id = await account(db_pool, 300)
    await job(db_pool, user_id, "transcribing", minutes=45, silent="20 seconds")
    state = await everything(db_pool)
    with pytest.raises(asyncpg.RaiseError, match="Stop the worker"):
        await run(db_pool, SWITCH)
    assert await everything(db_pool) == state
    assert await balance(db_pool, user_id) == 255


@pytest.mark.parametrize("status", ["queued", "transcribing", "rendering"])
async def test_a_video_the_switch_interrupts_gives_its_minutes_back(db_pool, status):
    """The worker was stopped in the middle: the next attempt reserves clips."""
    user_id = await account(db_pool, 300)
    job_id = await job(db_pool, user_id, status, minutes=45, silent="3 minutes")
    await run(db_pool, SWITCH)
    assert await balance(db_pool, user_id) == 12
    async with db_pool.acquire() as conn:
        assert await conn.fetchval(
            "select sum(delta) from credit_ledger where job_id = $1", job_id
        ) == 0
        # Until the worker takes it again, it can expect what was asked.
        assert await conn.fetchval(
            "select credits_estimated from jobs where id = $1", job_id
        ) == 3


async def test_a_finished_video_shows_its_cost_in_clips(db_pool):
    user_id = await account(db_pool, 300)
    done = await job(db_pool, user_id, "completed", minutes=45, charged=45)
    lost = await job(db_pool, user_id, "failed", charged=0)
    await run(db_pool, SWITCH)
    async with db_pool.acquire() as conn:
        shown = dict(map(tuple, await conn.fetch("select id, credits_charged from jobs")))
    assert shown == {done: 2, lost: 0}
    assert await balance(db_pool, user_id) == 11  # 255 minutes


async def paid_the_day_before(pool, user_id, stripe_now, *, then=0):  # noqa: F811
    """A Starter month as the previous version recorded it, less ``then`` minutes."""
    stripe_now["sub_1"] = subscription("price_starter")
    async with pool.acquire() as conn:
        await conn.execute(
            """with paid as (
                 insert into subscriptions (user_id, stripe_subscription_id, plan_code, status,
                                            current_period_start, current_period_end)
                 values ($1, 'sub_1', 'starter', 'active', to_timestamp($2), to_timestamp($3))
                 returning id
               ), period as (
                 insert into subscription_period_credits
                        (subscription_id, period_end, credits_granted)
                 select id, to_timestamp($3), 300 from paid
               )
               insert into credit_ledger
                      (user_id, delta, reason, subscription_id, stripe_invoice_id)
               select $1, line.delta, line.reason::credit_reason, paid.id, 'in_1'
                 from paid, (values (300, 'subscription_grant'), ($4, 'payment_reversed'))
                            as line (delta, reason)
                where line.delta <> 0""",
            user_id, P1, P2, then,
        )


@pytest.mark.parametrize(
    ("before", "after"),
    [pytest.param(0, 12, id="paid"), pytest.param(-103, 8, id="paid, then partly refunded")],
)
async def test_a_month_paid_the_day_before_can_be_refunded_the_day_after(
    db_pool, customer, stripe_now, payment, before, after  # noqa: F811
):
    await paid_the_day_before(db_pool, customer, stripe_now, then=before)
    await run(db_pool, SWITCH)
    assert await balance(db_pool, customer) == after

    # Stripe sends the payment again, the customer comes back: credited once.
    await deliver(db_pool, signed("invoice.paid", payment.invoice))
    await billing.sync_account(db_pool, user_id=str(customer))
    assert await balance(db_pool, customer) == after

    payment.refunded = 1000  # 10 of 29 euros: 4 clips of 12, whenever they were taken
    await deliver(db_pool, refund_event())
    assert await balance(db_pool, customer) == 8
    payment.refunded = 2900
    for _ in range(2):
        await deliver(db_pool, refund_event())
    assert await balance(db_pool, customer) == 0
    # No payment is kept any more: the limits of the trial are back.
    async with db_pool.acquire() as conn:
        await conn.execute(
            "update profiles set trial_granted_at = now() where user_id = $1", customer
        )
        assert await conn.fetchval(
            "select count(*) from trial_entitlements where user_id = $1", customer
        ) == 1


async def test_a_month_paid_the_day_before_is_upgraded_then_renewed(
    db_pool, customer, stripe_now  # noqa: F811
):
    await paid_the_day_before(db_pool, customer, stripe_now)
    await run(db_pool, SWITCH)
    stripe_now["sub_1"] = subscription("price_pro")
    await deliver(db_pool, signed("invoice.paid", invoice(
        "in_upgrade", "subscription_update",
        line("price_pro", P1 + 86_400, P2, 7600), line("price_starter", P1 + 86_400, P2, -2800))))
    stripe_now["sub_1"] = subscription("price_pro", start=P2, end=P3)
    await deliver(db_pool, signed("invoice.paid", invoice(
        "in_2", "subscription_cycle", line("price_pro", P2, P3, 7900))))
    assert await lines(db_pool, customer) == [
        (300, "minute", "subscription_grant"),
        (-300, "minute", "clip_conversion"), (12, "clip", "clip_conversion"),
        (24, "clip", "upgrade_grant"), (36, "clip", "subscription_renewal"),
    ]


async def test_the_way_back_counts_minutes_again_and_can_be_undone(
    db_pool, customer, stripe_now  # noqa: F811
):
    async def schema():
        async with db_pool.acquire() as conn:
            return (
                await conn.fetchval("select pg_get_viewdef('trial_entitlements'::regclass)"),
                [tuple(row) for row in await conn.fetch(
                    """select column_name, data_type from information_schema.columns
                        where table_name = 'credit_ledger' order by 1""")],
                [tuple(row) for row in await conn.fetch(
                    "select code, credits_per_period from plan_definitions order by 1")],
            )

    before = await schema()
    await paid_the_day_before(db_pool, customer, stripe_now)
    await run(db_pool, SWITCH)
    await job(db_pool, customer, "completed", minutes=2, charged=2)  # two clips delivered
    assert await balance(db_pool, customer) == 10

    await run(db_pool, WAY_BACK)
    assert await schema() == before
    assert await balance(db_pool, customer) == 250
    async with db_pool.acquire() as conn:
        assert await conn.fetchval("select credits_charged from jobs") == 50
        assert await conn.fetchval(
            "select credits_granted from subscription_period_credits") == 300
    state = await everything(db_pool)
    await run(db_pool, WAY_BACK)
    assert await everything(db_pool) == state

    await run(db_pool, SWITCH)
    assert await balance(db_pool, customer) == 10
