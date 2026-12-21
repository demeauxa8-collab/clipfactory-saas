"""Free trial rules as the database enforces them (20261222100100_free_trial.sql)."""

from uuid import uuid4

import asyncpg
import pytest

pytestmark = pytest.mark.asyncio


async def signup(pool, email: str):
    """What Supabase Auth does on sign-up: insert auth.users, the trigger does the rest."""
    user_id = uuid4()
    async with pool.acquire() as conn:
        await conn.execute("insert into auth.users (id, email) values ($1, $2)", user_id, email)
    return user_id


async def trial_state(pool, user_id):
    async with pool.acquire() as conn:
        return await conn.fetchrow(
            """select p.trial_granted_at is not null as granted,
                      coalesce((select sum(delta) from credit_ledger l
                                 where l.user_id = p.user_id), 0)::int as balance,
                      (select email_normalized from trial_claims c
                        where c.user_id = p.user_id) as claim,
                      t.trial_used
                 from profiles p
                 left join trial_entitlements t on t.user_id = p.user_id
                where p.user_id = $1""",
            user_id,
        )


async def test_signup_grants_fifteen_credits_once(db_pool):
    user = await signup(db_pool, "Trial.Tester+clips@gmail.com")
    state = await trial_state(db_pool, user)
    assert dict(state) == {
        "granted": True, "balance": 15, "claim": "trialtester@gmail.com", "trial_used": False,
    }
    async with db_pool.acquire() as conn:
        assert await conn.fetchval("select grant_trial($1)", user) == "already_granted"
        assert await conn.fetchval(
            "select array_agg(reason::text) from credit_ledger where user_id = $1", user
        ) == ["trial_grant"]
        limits = await conn.fetchrow(
            """select plan_code, max_video_minutes, max_clips_per_video, max_series_sources
                 from trial_entitlements where user_id = $1""",
            user,
        )
    assert dict(limits) == {
        "plan_code": "trial", "max_video_minutes": 15, "max_clips_per_video": 3,
        "max_series_sources": 1,
    }


@pytest.mark.parametrize(
    ("second", "gets_trial"),
    [
        ("trialtester@googlemail.com", False),
        ("TRIAL.TESTER@gmail.com", False),
        ("t.r.i.a.l.tester+promo@gmail.com", False),
        # Only Gmail drops dots and +suffix: another provider is another address.
        ("trial.tester@tests.clipsfactory.app", True),
    ],
)
async def test_one_trial_per_normalised_address(db_pool, second, gets_trial):
    await signup(db_pool, "trial.tester@gmail.com")
    other = await signup(db_pool, second)
    state = await trial_state(db_pool, other)
    assert state["granted"] is gets_trial
    assert state["balance"] == (15 if gets_trial else 0)


@pytest.mark.parametrize(
    "email", ["burner@yopmail.com", "qa@example.com", "qa@studio.test", "x@host.invalid"]
)
async def test_disposable_and_reserved_domains_get_no_trial(db_pool, email):
    user = await signup(db_pool, email)
    assert dict(await trial_state(db_pool, user)) == {
        "granted": False, "balance": 0, "claim": None, "trial_used": None,
    }
    async with db_pool.acquire() as conn:
        assert await conn.fetchval("select grant_trial($1)", user) == "blocked_domain"


async def test_email_normalisation(db_pool):
    async with db_pool.acquire() as conn:
        rows = await conn.fetch(
            """select value, normalize_email(value) as key from unnest($1::text[]) as value""",
            ["  First.Last+yt@GoogleMail.com ", "Jean.Dupont+x@Orange.FR", "no-at-sign",
             "two@@signs.com", "+only@gmail.com", "a b@gmail.com"],
        )
    assert {row["value"]: row["key"] for row in rows} == {
        "  First.Last+yt@GoogleMail.com ": "firstlast@gmail.com",
        "Jean.Dupont+x@Orange.FR": "jean.dupont+x@orange.fr",
        "no-at-sign": None,
        "two@@signs.com": None,
        "+only@gmail.com": None,
        "a b@gmail.com": None,
    }


async def test_a_paid_subscription_ends_the_trial_for_good(db_pool):
    user = await signup(db_pool, "creator@tests.clipsfactory.app")
    async with db_pool.acquire() as conn:
        # A checkout whose first payment never succeeded leaves the trial alone.
        await conn.execute(
            """insert into subscriptions (user_id, plan_code, status, stripe_subscription_id)
               values ($1, 'starter', 'incomplete_expired', 'sub_never_paid')""",
            user,
        )
        assert await conn.fetchval(
            "select count(*) from trial_entitlements where user_id = $1", user
        ) == 1
        await conn.execute(
            """insert into subscriptions (user_id, plan_code, status, stripe_subscription_id)
               values ($1, 'starter', 'active', 'sub_paid')""",
            user,
        )
        assert await conn.fetchval(
            "select count(*) from trial_entitlements where user_id = $1", user
        ) == 0
        await conn.execute("update subscriptions set status = 'canceled' where user_id = $1", user)
        assert await conn.fetchval(
            "select count(*) from trial_entitlements where user_id = $1", user
        ) == 0
        assert await conn.fetchval("select grant_trial($1)", user) == "already_granted"


async def test_paying_customers_never_get_a_trial(db_pool):
    user = await signup(db_pool, "agency@tests.clipsfactory.app")
    async with db_pool.acquire() as conn:
        # Simulate an account that paid before the trial existed.
        await conn.execute(
            "update profiles set trial_granted_at = null where user_id = $1", user
        )
        await conn.execute("delete from trial_claims where user_id = $1", user)
        await conn.execute(
            """insert into subscriptions (user_id, plan_code, status, stripe_subscription_id)
               values ($1, 'starter', 'canceled', 'sub_old')""",
            user,
        )
        assert await conn.fetchval("select grant_trial($1)", user) == "paid_customer"


async def job(pool, user_id, status: str):
    async with pool.acquire() as conn:
        await conn.execute(
            """insert into jobs (user_id, source_url, target_clip_count, status, credits_estimated)
               values ($1, 'https://youtu.be/abcdefghijk', 3, $2, 1)""",
            user_id,
            status,
        )


async def test_the_free_video_is_used_by_a_job_that_did_not_fail(db_pool):
    user = await signup(db_pool, "first.video@tests.clipsfactory.app")
    await job(db_pool, user, "queued")
    assert (await trial_state(db_pool, user))["trial_used"] is True
    async with db_pool.acquire() as conn:
        await conn.execute("update jobs set status = 'failed' where user_id = $1", user)
    # A failed attempt (wrong link, video too long, pipeline error) gives it back...
    assert (await trial_state(db_pool, user))["trial_used"] is False
    await job(db_pool, user, "completed")
    assert (await trial_state(db_pool, user))["trial_used"] is True


async def test_failed_attempts_are_bounded_to_three(db_pool):
    user = await signup(db_pool, "retry@tests.clipsfactory.app")
    for _ in range(2):
        await job(db_pool, user, "failed")
    assert (await trial_state(db_pool, user))["trial_used"] is False
    await job(db_pool, user, "failed")
    assert (await trial_state(db_pool, user))["trial_used"] is True


async def test_disabling_the_trial_plan_stops_new_grants_only(db_pool):
    early = await signup(db_pool, "early@tests.clipsfactory.app")
    async with db_pool.acquire() as conn:
        await conn.execute("update plan_definitions set is_active = false where code = 'trial'")
    late = await signup(db_pool, "late@tests.clipsfactory.app")
    assert (await trial_state(db_pool, early))["granted"] is True
    assert (await trial_state(db_pool, early))["trial_used"] is False
    assert (await trial_state(db_pool, late))["granted"] is False
    async with db_pool.acquire() as conn:
        assert await conn.fetchval("select grant_trial($1)", late) == "trial_disabled"


async def test_signup_survives_a_failing_grant(db_pool):
    async with db_pool.acquire() as conn:
        await conn.execute(
            """alter table credit_ledger add constraint injected_failure
               check (reason <> 'trial_grant')"""
        )
    user = await signup(db_pool, "unlucky@tests.clipsfactory.app")
    async with db_pool.acquire() as conn:
        assert await conn.fetchval("select count(*) from profiles where user_id = $1", user) == 1
        # The whole grant rolled back to its savepoint: no half-claimed address.
        assert await conn.fetchval("select count(*) from trial_claims") == 0
        await conn.execute("alter table credit_ledger drop constraint injected_failure")
        assert await conn.fetchval("select grant_trial($1)", user) == "granted"


async def test_clients_read_their_own_trial_and_cannot_grant_one(db_pool):
    mine = await signup(db_pool, "me@tests.clipsfactory.app")
    await signup(db_pool, "someone.else@tests.clipsfactory.app")
    async with db_pool.acquire() as conn, conn.transaction():
        await conn.execute("set local role authenticated")
        await conn.fetchval("select set_config('request.jwt.claim.sub', $1, true)", str(mine))
        rows = await conn.fetch("select user_id, trial_used from trial_entitlements")
        assert [(row["user_id"], row["trial_used"]) for row in rows] == [(mine, False)]
        for statement in (
            "select grant_trial(auth.uid())",
            "select * from trial_claims",
            "select * from trial_blocked_domains",
            "update profiles set trial_granted_at = now()",
        ):
            with pytest.raises(asyncpg.InsufficientPrivilegeError):
                async with conn.transaction():
                    await conn.execute(statement)
    async with db_pool.acquire() as conn, conn.transaction():
        await conn.execute("set local role anon")
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await conn.execute("select * from trial_entitlements")
