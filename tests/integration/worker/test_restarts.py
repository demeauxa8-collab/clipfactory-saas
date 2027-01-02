"""A failure of ours puts the video back in the queue; a ready clip is never taken back."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import asyncpg
import pytest
from app import main
from app.pipeline import job_state, runner
from app.pipeline.ffmpeg import FFmpegError, YtDlpError
from app.pipeline.job_state import claim_job, reserve_clips
from app.pipeline.transcribe import TranscriptionHTTPError
from app.pipeline.v4 import door
from test_runner_delivery import new_job, offline_pipeline  # noqa: F401

pytestmark = pytest.mark.asyncio


async def video(pool, job_id):
    async with pool.acquire() as conn:
        job = await conn.fetchrow("select * from jobs where id = $1", job_id)
        balance = await conn.fetchval(
            "select sum(delta) from credit_ledger where user_id = $1", job["user_id"]
        )
        clips = await conn.fetch("select * from clips where job_id = $1 order by idx", job_id)
    return job, balance, clips


async def started(pool, account, job_id):
    """The worker takes the video and reserves the 2 clips it asks for."""
    token = str(uuid4())
    async with pool.acquire() as conn:
        assert await claim_job(conn, job_id, token=token) is not None
        await reserve_clips(conn, job_id=job_id, user_id=str(account[0]), token=token, asked=2)
    return token


async def interrupted(pool, account, job_id, token):
    async with pool.acquire() as conn:
        await job_state.restart_or_fail(
            conn, job_id=job_id, user_id=str(account[0]), token=token,
            code="worker_interrupted", step="interrupted", message="The worker stopped.",
        )


async def test_an_interrupted_video_goes_back_to_the_queue_and_holds_nothing(db_pool, account):
    job_id = await new_job(db_pool, account)
    token = await started(db_pool, account, job_id)
    await interrupted(db_pool, account, job_id, token)
    job, balance, _ = await video(db_pool, job_id)
    assert (job["status"], job["current_step"], job["retry_count"]) == ("queued", "restarting", 1)
    assert (job["error_code"], job["worker_id"], balance) == (None, None, 10)
    async with db_pool.acquire() as conn:
        assert str(await conn.fetchval(main.NEXT_SINGLE_JOB_SQL)) == job_id
        # The attempt that lost the video can no longer touch it.
        assert not await job_state.renew_lease(conn, job_id=job_id, token=token)


async def test_a_video_that_keeps_stopping_the_worker_ends_refunded(db_pool, account):
    job_id = await new_job(db_pool, account)
    for _ in range(2):  # the promise itself: two more tries, then the credits come back
        await interrupted(db_pool, account, job_id, await started(db_pool, account, job_id))
        assert (await video(db_pool, job_id))[0]["status"] == "queued"
    await interrupted(db_pool, account, job_id, await started(db_pool, account, job_id))
    job, balance, _ = await video(db_pool, job_id)
    assert (job["status"], job["error_code"], balance) == ("failed", "worker_interrupted", 10)


async def test_the_second_restart_lets_the_other_videos_go_first(db_pool, account):
    async with db_pool.acquire() as conn:
        suspect, other = [
            await conn.fetchval(
                """insert into jobs (user_id, campaign_id, source_url, target_clip_count,
                                     credits_estimated, queued_at)
                   values ($1, $2, 'https://youtu.be/test', 3, 1, now() - $3::text::interval)
                   returning id""",
                *account, waited,
            )
            for waited in ("2 minutes", "1 minute")
        ]
        await conn.execute("update jobs set retry_count = 1 where id = $1", suspect)
        assert await conn.fetchval(main.NEXT_SINGLE_JOB_SQL) == suspect
        await conn.execute("update jobs set retry_count = 2 where id = $1", suspect)
        assert await conn.fetchval(main.NEXT_SINGLE_JOB_SQL) == other


async def test_a_ready_clip_survives_a_restart_and_only_the_missing_ones_are_made(
    db_pool, account, offline_pipeline, monkeypatch  # noqa: F811
):
    offline_pipeline.append("the fixture rejects its first render; not this time")
    render = runner.render_prepared_candidate
    second_clip = asyncio.Event()

    async def stops_on_the_second_clip(**kwargs):
        if kwargs["out_path"].endswith("clip_1.mp4"):
            second_clip.set()
            await asyncio.Event().wait()
        return await render(**kwargs)

    monkeypatch.setattr(runner, "render_prepared_candidate", stops_on_the_second_clip)
    job_id = await new_job(db_pool, account)
    attempt = asyncio.create_task(runner.run_job(db_pool, job_id))
    await asyncio.wait_for(second_clip.wait(), 5)
    attempt.cancel()
    with pytest.raises(asyncio.CancelledError):
        await attempt
    job, balance, first = await video(db_pool, job_id)
    # The clip it delivered stays paid, the other one is given back while the video waits.
    assert (job["status"], balance, len(first)) == ("queued", 9, 1)

    monkeypatch.setattr(runner, "render_prepared_candidate", render)
    await runner.run_job(db_pool, job_id)
    job, balance, clips = await video(db_pool, job_id)
    assert (job["status"], job["credits_charged"], balance) == ("completed", 2, 8)
    assert [clip["idx"] for clip in clips] == [0, 1]
    assert clips[0]["id"] == first[0]["id"]
    assert clips[0]["start_seconds"] != clips[1]["start_seconds"]  # not the same moment twice


@pytest.mark.parametrize("left", [10, 1])
async def test_a_video_stopped_after_its_last_clip_is_delivered(db_pool, account, left):
    """It asks for 2 clips; with 1 left on the account, its first clip is its last."""
    async with db_pool.acquire() as conn:
        await conn.execute(
            """insert into credit_ledger (user_id, delta, reason)
               values ($1, $2, 'manual_adjustment')""",
            account[0], left - 10,
        )
    job_id = await new_job(db_pool, account)
    token = await started(db_pool, account, job_id)
    clips_due = min(2, left)
    async with db_pool.acquire() as conn:
        for idx in range(clips_due):
            await conn.execute(
                """insert into clips (job_id, user_id, idx, start_seconds, end_seconds, r2_key)
                   values ($1, $2, $3, 1, 20, 'clips/x.mp4')""",
                job_id, account[0], idx,
            )
    await interrupted(db_pool, account, job_id, token)
    job, balance, clips = await video(db_pool, job_id)
    assert (job["status"], job["credits_charged"], balance) == (
        "completed", clips_due, left - clips_due)
    assert (job["error_code"], len(clips)) == (None, clips_due)
    assert job["finished_at"] is not None


async def test_when_restarts_run_out_only_the_ready_clip_is_charged(
    db_pool, account
):
    job_id = await new_job(db_pool, account)
    token = await started(db_pool, account, job_id)
    async with db_pool.acquire() as conn:
        await conn.execute("update jobs set retry_count = $2 where id = $1", job_id,
                           job_state.MAX_RESTARTS)
        await conn.execute(
            """insert into clips (job_id, user_id, idx, start_seconds, end_seconds, r2_key)
               values ($1, $2, 0, 1, 20, 'clips/x.mp4')""",
            job_id, account[0],
        )
    await interrupted(db_pool, account, job_id, token)
    job, balance, clips = await video(db_pool, job_id)
    assert (job["status"], job["error_code"], len(clips)) == ("completed", "clips_missing", 1)
    assert (job["credits_charged"], balance) == (1, 9)


async def test_a_restarted_video_stops_at_what_it_made_when_nothing_is_left(
    db_pool, account, offline_pipeline  # noqa: F811
):
    """The month is refunded while the video waits to start again, one clip delivered."""
    job_id = await new_job(db_pool, account)
    token = await started(db_pool, account, job_id)
    async with db_pool.acquire() as conn:
        await conn.execute(
            """insert into clips (job_id, user_id, idx, start_seconds, end_seconds, r2_key)
               values ($1, $2, 0, 1, 20, 'clips/x.mp4')""",
            job_id, account[0],
        )
    await interrupted(db_pool, account, job_id, token)
    async with db_pool.acquire() as conn:
        await conn.execute(
            """insert into credit_ledger (user_id, delta, reason)
               values ($1, -9, 'payment_reversed')""",
            account[0],
        )

    await runner.run_job(db_pool, job_id)
    job, balance, clips = await video(db_pool, job_id)
    assert (job["status"], job["credits_charged"], balance, len(clips)) == ("completed", 1, 0, 1)
    runner.transcribe.assert_not_awaited()  # paid for nothing otherwise


@pytest.mark.parametrize(
    ("stage", "error", "outcome"),
    [
        ("transcribe", TranscriptionHTTPError(503), "provider_unavailable"),
        ("transcribe", asyncpg.ConnectionDoesNotExistError("closed"), "transcription_failed"),
        ("transcribe", ConnectionResetError("pooler"), "transcription_failed"),
        ("yt_dlp_download", YtDlpError("[network] no route", category="network"),
         "network_unavailable"),
        ("yt_dlp_download", YtDlpError("[bot_check] sign in", category="bot_check"),
         "source_blocked"),
        ("yt_dlp_download", YtDlpError("[disk_full] no space", category="disk_full"),
         "source_blocked"),
    ],
)
async def test_a_failure_of_ours_restarts_the_video_then_gives_up(
    db_pool, account, offline_pipeline, monkeypatch, stage, error, outcome  # noqa: F811
):
    """The provider answers meanwhile: it is this video that does not go through."""
    monkeypatch.setattr(runner, "provider_answers", AsyncMock(return_value=True))
    working = getattr(runner, stage)
    monkeypatch.setattr(runner, stage, AsyncMock(side_effect=error))
    job_id = await new_job(db_pool, account)
    assert await runner.run_job(db_pool, job_id) == outcome
    job, balance, _ = await video(db_pool, job_id)
    assert (job["status"], job["current_step"], balance) == ("queued", "restarting", 10)

    monkeypatch.setattr(runner, stage, working)
    assert await runner.run_job(db_pool, job_id) is None
    assert (await video(db_pool, job_id))[0]["status"] == "completed"

    # The same failure, but it lasts.
    monkeypatch.setattr(runner, stage, AsyncMock(side_effect=error))
    lasting = await new_job(db_pool, account)
    for _ in range(job_state.MAX_RESTARTS + 1):
        assert await runner.run_job(db_pool, lasting) == outcome
    job, _, _ = await video(db_pool, lasting)
    assert (job["status"], job["error_code"]) == ("failed", outcome)


@pytest.mark.parametrize(
    ("stage", "error", "code"),
    [
        ("yt_dlp_download", YtDlpError("[unavailable] gone", category="unavailable"),
         "download_failed"),
        ("yt_dlp_download", YtDlpError("[login_required] private", category="login_required"),
         "download_failed"),
        # Ours, but trying again would hold everybody for another quarter of an hour.
        ("yt_dlp_download", YtDlpError("[timeout] 900 s", category="timeout"), "source_blocked"),
        ("_run_simple_path", KeyError("a bug"), "internal_error"),
    ],
)
async def test_what_would_fail_again_fails_at_once(
    db_pool, account, offline_pipeline, monkeypatch, stage, error, code  # noqa: F811
):
    monkeypatch.setattr(runner, stage, AsyncMock(side_effect=error))
    job_id = await new_job(db_pool, account)
    assert await runner.run_job(db_pool, job_id) == code
    job, balance, _ = await video(db_pool, job_id)
    assert (job["status"], job["error_code"], balance) == ("failed", code, 10)


async def test_what_a_video_cost_is_known_even_when_it_gave_nothing(
    db_pool, account, offline_pipeline, monkeypatch  # noqa: F811
):
    """The bill of the month counts it, and a restart never makes it smaller."""
    async def stops(error, usd):
        async def path(*, ctx, **_others):
            ctx.analysis_cost_usd = usd
            raise error

        monkeypatch.setattr(runner, "_run_simple_path", path)
        await runner.run_job(db_pool, job_id)
        job, _, _ = await video(db_pool, job_id)
        return job["status"], job["total_cost_estimate_cents"]

    monkeypatch.setattr(runner, "provider_answers", AsyncMock(return_value=True))
    job_id = await new_job(db_pool, account)
    status, listened = await stops(TranscriptionHTTPError(503), 0)
    assert status == "queued"
    status, cents = await stops(TranscriptionHTTPError(503), 2.5)
    assert (status, cents) == ("queued", (listened or 0) + 250)
    assert await stops(KeyError("a bug"), 1.0) == ("failed", cents)


async def test_a_video_at_its_limit_ends_there_and_costs_its_owner_nothing(
    db_pool, account, offline_pipeline, monkeypatch  # noqa: F811
):
    """Put back in the queue, or sent again as the page would say, it would start a new bill."""
    monkeypatch.setattr(runner, "_run_simple_path", AsyncMock(side_effect=door.Spent("cut: 12 $")))
    job_id = await new_job(db_pool, account)
    assert await runner.run_job(db_pool, job_id) == "video_too_heavy"
    job, balance, clips = await video(db_pool, job_id)
    assert (job["status"], job["error_code"], job["retry_count"]) == ("failed", "video_too_heavy", 0)
    assert (balance, list(clips)) == (10, [])
    assert "$" not in job["error_message"]


@pytest.mark.parametrize(
    ("stage", "error", "outcome", "asks"),
    [
        ("transcribe", TranscriptionHTTPError(503), "provider_unavailable", True),
        ("transcribe", asyncpg.ConnectionDoesNotExistError("closed"), "transcription_failed", True),
        ("yt_dlp_download", YtDlpError("[network] no route", category="network"),
         "network_unavailable", True),
        # Our bill is unpaid: there is nothing to ask.
        ("transcribe", TranscriptionHTTPError(402), "provider_unavailable", False),
    ],
)
async def test_an_outage_never_costs_a_video_one_of_its_restarts(
    db_pool, account, offline_pipeline, monkeypatch, stage, error, outcome, asks  # noqa: F811
):
    """It may last a night, and meet a video sent the day before that has no restart left."""
    working, answers = getattr(runner, stage), AsyncMock(return_value=False)
    monkeypatch.setattr(runner, "provider_answers", answers)
    monkeypatch.setattr(runner, stage, AsyncMock(side_effect=error))
    job_id = await new_job(db_pool, account)
    spent = job_state.MAX_RESTARTS
    await db_pool.execute(
        "update jobs set queued_at = now() - interval '1 day', retry_count = $2 where id = $1",
        job_id, spent,
    )
    for _ in range(3):
        assert await runner.run_job(db_pool, job_id) == outcome
        job, balance, _ = await video(db_pool, job_id)
        assert (job["status"], job["retry_count"], balance) == ("queued", spent, 10)
    assert bool(answers.await_count) is asks

    monkeypatch.setattr(runner, stage, working)
    assert await runner.run_job(db_pool, job_id) is None
    assert (await video(db_pool, job_id))[0]["status"] == "completed"


async def test_a_video_canceled_during_an_outage_stays_canceled(
    db_pool, account, offline_pipeline, monkeypatch  # noqa: F811
):
    """Its owner gives up while we ask the provider: it must not come back to the queue."""
    job_id = await new_job(db_pool, account)

    async def canceled_meanwhile():
        await db_pool.execute("update jobs set status = 'canceled' where id = $1", job_id)
        return False

    monkeypatch.setattr(runner, "provider_answers", canceled_meanwhile)
    monkeypatch.setattr(runner, "transcribe", AsyncMock(side_effect=TranscriptionHTTPError(503)))
    await runner.run_job(db_pool, job_id)
    assert (await video(db_pool, job_id))[0]["status"] == "canceled"


async def test_an_attempt_that_lost_its_video_leaves_the_memory_to_the_one_that_has_it(
    db_pool, account, offline_pipeline, monkeypatch, tmp_path  # noqa: F811
):
    """What was paid for is being read by the other attempt, and the video has not failed."""
    job_id, told = await new_job(db_pool, account), []
    monkeypatch.setattr(
        runner.analytics, "track", lambda *_args, event_name, **_kwargs: told.append(event_name)
    )
    monkeypatch.setattr(runner.analytics, "fire_and_forget", lambda _event: None)
    transcribe = runner.transcribe

    async def taken_over_meanwhile(*args, **kwargs):
        await db_pool.execute("update jobs set worker_id = 'another' where id = $1", job_id)
        return await transcribe(*args, **kwargs)

    monkeypatch.setattr(runner, "transcribe", taken_over_meanwhile)
    assert await runner.run_job(db_pool, job_id) == "job_ownership_lost"
    assert (tmp_path / job_id / "memory" / "transcript.json").exists()
    assert told == ["job_started"]
    job, _, _ = await video(db_pool, job_id)
    assert (job["status"], job["worker_id"]) == ("transcribing", "another")


@pytest.mark.parametrize("damage", ["cut off", "unreadable"])
async def test_a_damaged_download_is_fetched_again_not_cut_into_clips(
    db_pool, account, offline_pipeline, monkeypatch, damage  # noqa: F811
):
    probe = SimpleNamespace(has_audio=True, has_video=True, width=1280, height=720,
                            video_fps=30.0, duration_seconds=121.0)
    monkeypatch.setattr(runner, "probe_media", AsyncMock(return_value=probe))
    if damage == "cut off":
        monkeypatch.setattr(runner, "is_cut_off", AsyncMock(side_effect=[True, False]))
    else:
        monkeypatch.setattr(runner, "is_cut_off", AsyncMock(return_value=False))
        monkeypatch.setattr(
            runner, "probe_duration_seconds", AsyncMock(side_effect=[FFmpegError("moov"), 121.0])
        )
    job_id = await new_job(db_pool, account)
    assert await runner.run_job(db_pool, job_id) == "source_blocked"
    job, balance, _ = await video(db_pool, job_id)
    assert (job["status"], job["current_step"], balance) == ("queued", "restarting", 10)
    runner.transcribe.assert_not_awaited()
    assert await runner.run_job(db_pool, job_id) is None
    assert (await video(db_pool, job_id))[0]["status"] == "completed"
