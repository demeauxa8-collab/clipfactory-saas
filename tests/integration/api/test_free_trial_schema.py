"""Free trial rules as the database enforces them (20261222100100_free_trial.sql)."""

import asyncio
import hashlib
from pathlib import Path
from uuid import uuid4

import asyncpg
import pytest

pytestmark = pytest.mark.asyncio


def digest(address: str) -> str:
    return hashlib.sha256(address.encode()).hexdigest()


async def signup(pool, email: str, *, confirm: bool = True):
    """What Supabase Auth does: insert auth.users, then (magic link clicked) confirm it."""
    user_id = uuid4()
    async with pool.acquire() as conn:
        await conn.execute("insert into auth.users (id, email) values ($1, $2)", user_id, email)
        if confirm:
            await conn.execute(
                "update auth.users set email_confirmed_at = now() where id = $1", user_id
            )
    return user_id


async def trial_state(pool, user_id):
    async with pool.acquire() as conn:
        return await conn.fetchrow(
            """select p.trial_granted_at is not null as granted,
                      coalesce((select sum(delta) from credit_ledger l
                                 where l.user_id = p.user_id), 0)::int as balance,
                      (select email_hash from trial_claims c
                        where c.user_id = p.user_id) as claim,
                      t.trial_used
                 from profiles p
                 left join trial_entitlements t on t.user_id = p.user_id
                where p.user_id = $1""",
            user_id,
        )


async def test_confirmed_signup_gets_its_free_clip_once(db_pool):
    user = await signup(db_pool, "Trial.Tester+clips@gmail.com")
    state = await trial_state(db_pool, user)
    assert dict(state) == {
        "granted": True, "balance": 1, "claim": digest("trialtester@gmail.com"),
        "trial_used": False,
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
        "plan_code": "trial", "max_video_minutes": 30, "max_clips_per_video": 3,
        "max_series_sources": 1,
    }


@pytest.mark.parametrize("clips", [1, 3])
async def test_the_size_of_the_trial_is_one_setting(db_pool, clips):
    already_there = await signup(db_pool, "first@tests.clipsfactory.app")
    trial_migration = Path(__file__).resolve().parents[3] / (
        "db/migrations/20261222100100_free_trial.sql"
    )
    async with db_pool.acquire() as conn:
        await conn.execute(
            "update plan_definitions set credits_per_period = $1 where code = 'trial'", clips
        )
        # Running every migration again must not put the size back.
        await conn.execute(trial_migration.read_text())
    newcomer = await signup(db_pool, "second@tests.clipsfactory.app")
    assert (await trial_state(db_pool, newcomer))["balance"] == clips
    assert (await trial_state(db_pool, already_there))["balance"] == 1


async def test_an_unconfirmed_address_reserves_nothing_until_the_link_is_clicked(db_pool):
    """Review F8: creating users through the auth API must not reserve trials."""
    user = await signup(db_pool, "trial.tester@gmail.com", confirm=False)
    assert (await trial_state(db_pool, user))["granted"] is False
    async with db_pool.acquire() as conn:
        assert await conn.fetchval("select grant_trial($1)", user) == "email_not_confirmed"
        assert await conn.fetchval("select count(*) from trial_claims") == 0
        # The owner of the address clicks the link: the trial follows.
        await conn.execute("update auth.users set email_confirmed_at = now() where id = $1", user)
    assert (await trial_state(db_pool, user))["balance"] == 1


async def test_an_address_confirmed_by_an_oauth_provider_gets_the_trial_at_signup(db_pool):
    user_id = uuid4()
    async with db_pool.acquire() as conn:
        await conn.execute(
            """insert into auth.users (id, email, email_confirmed_at)
               values ($1, 'google.signup@gmail.com', now())""",
            user_id,
        )
    assert (await trial_state(db_pool, user_id))["balance"] == 1


async def test_only_a_digest_of_the_address_is_kept(db_pool):
    """Review F14: the claim outlives the account, the address does not."""
    user = await signup(db_pool, "kept.private@tests.clipsfactory.app")
    async with db_pool.acquire() as conn:
        await conn.execute("delete from auth.users where id = $1", user)
        claim = await conn.fetchrow("select email_hash, user_id from trial_claims")
    assert dict(claim) == {
        "email_hash": digest("kept.private@tests.clipsfactory.app"), "user_id": None,
    }
    # Signing up again with the same address does not reset the trial.
    again = await signup(db_pool, "kept.private@tests.clipsfactory.app")
    assert (await trial_state(db_pool, again))["granted"] is False


@pytest.mark.parametrize(
    ("second", "gets_trial"),
    [
        ("trialtester@googlemail.com", False),
        ("TRIAL.TESTER@gmail.com", False),
        ("t.r.i.a.l.tester+promo@gmail.com", False),
        # Dots only matter at Gmail: another provider is another address.
        ("trial.tester@tests.clipsfactory.app", True),
    ],
)
async def test_one_trial_per_normalised_address(db_pool, second, gets_trial):
    await signup(db_pool, "trial.tester@gmail.com")
    other = await signup(db_pool, second)
    state = await trial_state(db_pool, other)
    assert state["granted"] is gets_trial
    assert state["balance"] == (1 if gets_trial else 0)


@pytest.mark.parametrize("alias", ["agency+2@outlook.fr", "Agency+clips@Outlook.FR"])
async def test_plus_aliases_are_the_same_mailbox_at_every_provider(db_pool, alias):
    """Review F17: Outlook, iCloud, Proton, Fastmail... also deliver +aliases."""
    await signup(db_pool, "agency@outlook.fr")
    assert (await trial_state(db_pool, await signup(db_pool, alias)))["granted"] is False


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
        "Jean.Dupont+x@Orange.FR": "jean.dupont@orange.fr",
        "no-at-sign": None,
        "two@@signs.com": None,
        "+only@gmail.com": None,
        "a b@gmail.com": None,
    }


async def on_trial(conn, user) -> bool:
    return await conn.fetchval(
        "select exists (select 1 from trial_entitlements where user_id = $1)", user
    )


async def test_a_payment_ends_the_trial_and_a_status_does_not(db_pool):
    user = await signup(db_pool, "creator@tests.clipsfactory.app")
    async with db_pool.acquire() as conn:
        subscription_id = await conn.fetchval(
            """insert into subscriptions (user_id, plan_code, status, stripe_subscription_id)
               values ($1, 'starter', 'incomplete', 'sub_1') returning id""",
            user,
        )
        for unpaid in ("incomplete_expired", "active", "past_due", "canceled"):
            await conn.execute("update subscriptions set status = $1", unpaid)
            assert await on_trial(conn, user), unpaid
        await conn.execute(
            """insert into credit_ledger (user_id, delta, reason, subscription_id)
               values ($1, 12, 'subscription_grant', $2)""",
            user, subscription_id,
        )
        assert not await on_trial(conn, user)  # for good: the plan above is already canceled
        # Unless the money went back: the clips of the trial are locked again.
        await conn.execute(
            """insert into credit_ledger (user_id, delta, reason, subscription_id)
               values ($1, -12, 'payment_reversed', $2)""",
            user, subscription_id,
        )
        assert await on_trial(conn, user)
        assert await conn.fetchval("select grant_trial($1)", user) == "already_granted"


async def test_a_plan_opened_by_hand_ends_the_trial(db_pool):
    """An offered plan has no Stripe subscription, hence no paid invoice either."""
    user = await signup(db_pool, "guest@tests.clipsfactory.app")
    async with db_pool.acquire() as conn:
        await conn.execute(
            "insert into subscriptions (user_id, plan_code, status) values ($1, 'starter', 'active')",
            user,
        )
        assert not await on_trial(conn, user)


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


async def job(pool, user_id, status: str, error_code: str | None = None):
    async with pool.acquire() as conn:
        await conn.execute(
            """insert into jobs (user_id, source_url, target_clip_count, status, error_code,
                                 credits_estimated)
               values ($1, 'https://youtu.be/abcdefghijk', 3, $2, $3, 1)""",
            user_id,
            status,
            error_code,
        )


async def test_the_free_video_is_used_by_a_job_that_did_not_fail(db_pool):
    user = await signup(db_pool, "first.video@tests.clipsfactory.app")
    await job(db_pool, user, "queued")
    assert (await trial_state(db_pool, user))["trial_used"] is True
    async with db_pool.acquire() as conn:
        await conn.execute(
            "update jobs set status = 'failed', error_code = 'video_too_long' where user_id = $1",
            user,
        )
    # A failed attempt (wrong link, video too long...) gives it back...
    assert (await trial_state(db_pool, user))["trial_used"] is False
    await job(db_pool, user, "completed")
    assert (await trial_state(db_pool, user))["trial_used"] is True


async def test_three_failures_caused_by_the_video_end_the_trial(db_pool):
    user = await signup(db_pool, "retry@tests.clipsfactory.app")
    for code in ("invalid_url", "probe_failed"):
        await job(db_pool, user, "failed", code)
    assert (await trial_state(db_pool, user))["trial_used"] is False
    await job(db_pool, user, "failed", "download_failed")
    assert (await trial_state(db_pool, user))["trial_used"] is True


@pytest.mark.parametrize(
    "code",
    ["invalid_url", "download_failed", "probe_failed", "no_speech", "no_clips_selected",
     "render_qc_failed"],
)
async def test_every_failure_explained_by_the_video_counts(db_pool, code):
    """Each one cost a download, sometimes a transcription: three are enough."""
    user = await signup(db_pool, "same.failure@tests.clipsfactory.app")
    for _ in range(3):
        assert (await trial_state(db_pool, user))["trial_used"] is False
        await job(db_pool, user, "failed", code)
    assert (await trial_state(db_pool, user))["trial_used"] is True


async def test_videos_over_the_limit_leave_the_trial_alone(db_pool):
    """Refused on their length, before any download: somebody finds the limit by trying."""
    user = await signup(db_pool, "long.streams@tests.clipsfactory.app")
    for _ in range(9):
        await job(db_pool, user, "failed", "video_too_long")
        assert (await trial_state(db_pool, user))["trial_used"] is False
    await job(db_pool, user, "failed", "video_too_long")  # ten attempts in all is the outer bound
    assert (await trial_state(db_pool, user))["trial_used"] is True


async def test_our_own_outages_do_not_use_the_trial(db_pool):
    """Review F9: three clicks during a queue outage must not end the trial."""
    user = await signup(db_pool, "outage@tests.clipsfactory.app")
    for code in ("queue_unavailable", "queue_unavailable", "worker_interrupted",
                 "internal_error", "job_ownership_lost"):
        await job(db_pool, user, "failed", code)
    assert (await trial_state(db_pool, user))["trial_used"] is False
    # Ten attempts in all is still the outer bound.
    for _ in range(5):
        await job(db_pool, user, "failed", "queue_unavailable")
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


async def test_two_grants_at_the_same_moment_give_one_trial(db_pool):
    """A link clicked twice, or clicked while the first video is sent."""
    async with db_pool.acquire() as first, db_pool.acquire() as second:
        await first.execute("update plan_definitions set is_active = false where code = 'trial'")
        user = await signup(db_pool, "clicks.twice@tests.clipsfactory.app")
        await first.execute("update plan_definitions set is_active = true where code = 'trial'")
        async with first.transaction():
            assert await first.fetchval("select grant_trial($1)", user) == "granted"
            other = asyncio.create_task(second.fetchval("select grant_trial($1)", user))
            assert not (await asyncio.wait([other], timeout=0.3))[0]
        assert await other == "already_granted"
    assert (await trial_state(db_pool, user))["balance"] == 1


async def test_confirmation_survives_a_failing_grant(db_pool):
    async with db_pool.acquire() as conn:
        await conn.execute(
            """alter table credit_ledger add constraint injected_failure
               check (reason <> 'trial_grant')"""
        )
    user = await signup(db_pool, "unlucky@tests.clipsfactory.app")
    async with db_pool.acquire() as conn:
        assert await conn.fetchval(
            "select email_confirmed_at is not null from auth.users where id = $1", user
        )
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
