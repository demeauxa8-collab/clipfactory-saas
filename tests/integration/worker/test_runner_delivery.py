import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from app.models import ArcSegmentSpec, StoryArc, Transcript, TranscriptWord
from app.pipeline import clip_store, runner, vision
from app.pipeline.clip_render import ClipRejected
from app.pipeline.ffmpeg import YtDlpError
from app.pipeline.job_state import MAX_RESTARTS, video_not_finished
from app.pipeline.transcribe import TranscriptionHTTPError
from app.providers import ProviderError
from app.providers.base import ImageInput, LLMCallResult

pytestmark = pytest.mark.asyncio


@pytest.fixture
def offline_pipeline(monkeypatch, tmp_path):
    settings = runner.get_settings().model_copy(
        update={"worker_tmp_dir": str(tmp_path), "selection_method": "legacy"}
    )
    monkeypatch.setattr(runner, "get_settings", lambda: settings)
    monkeypatch.setattr(
        runner.analytics, "fire_and_forget", lambda coroutine: coroutine.close()
    )
    monkeypatch.setattr(
        runner, "_provider_pair", lambda: (SimpleNamespace(name="offline"), None)
    )
    monkeypatch.setattr(runner, "_validate_url", AsyncMock())

    async def download(url, workdir, *, max_minutes):
        path = Path(workdir) / "source.mp4"
        path.write_bytes(
            b"source fixture; media stages are mocked in this database test"
        )
        return str(path)

    monkeypatch.setattr(runner, "yt_dlp_download", download)
    monkeypatch.setattr(runner, "fetch_page_info", AsyncMock(return_value={}))
    monkeypatch.setattr(runner, "fetch_audience_heatmap", AsyncMock(return_value=None))
    monkeypatch.setattr(runner, "fetch_source_language", AsyncMock(return_value=None))
    monkeypatch.setattr(
        runner, "probe_duration_seconds", AsyncMock(return_value=121.0)
    )
    words = [TranscriptWord(f"word{i}", i * 0.5, i * 0.5 + 0.45) for i in range(180)]
    transcript = Transcript(" ".join(word.word for word in words), words)
    monkeypatch.setattr(runner, "transcribe", AsyncMock(return_value=transcript))
    arcs = [
        StoryArc(
            f"Candidate {i}",
            "single",
            [
                ArcSegmentSpec(
                    "single",
                    start,
                    start + 14.45,
                    " ".join(
                        word.word
                        for word in words
                        if start <= word.start < start + 14.5
                    ),
                )
            ],
            "Complete source passage",
            90 - i,
            "low",
        )
        for i, start in enumerate([1, 31, 61])
    ]
    monkeypatch.setattr(runner, "_run_simple_path", AsyncMock(return_value=arcs))
    monkeypatch.setattr(
        runner, "deep_vision_for_arc", AsyncMock(return_value=([], 0, 0))
    )
    monkeypatch.setattr(runner, "_guard_black_open", AsyncMock(return_value=True))
    calls = []

    async def render(**kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            raise ClipRejected("test: rejected first candidate")
        output = Path(kwargs["out_path"])
        output.write_bytes(b"mock rendered bytes")
        manifest = output.with_suffix(".manifest.json")
        manifest.write_text("{}")
        return SimpleNamespace(
            rendered_duration_seconds=14.45, manifest_path=str(manifest)
        )

    monkeypatch.setattr(runner, "render_prepared_candidate", render)
    monkeypatch.setattr(
        clip_store, "upload_file", lambda path, *args: Path(path).stat().st_size
    )
    from app.pipeline import job_artifacts

    monkeypatch.setattr(
        job_artifacts, "upload_file", lambda path, *args: Path(path).stat().st_size
    )
    return calls


async def new_job(pool, account):
    async with pool.acquire() as conn:
        return str(
            await conn.fetchval(
                """insert into jobs (user_id, campaign_id, source_url,
            target_clip_count, credits_estimated) values ($1, $2, 'https://youtu.be/test', 2, 1)
            returning id""",
                *account,
            )
        )


async def new_job_on_its_last_attempt(pool, account):
    """Restarts used up and sent long ago: whatever happens next is final."""
    job_id = await new_job(pool, account)
    async with pool.acquire() as conn:
        await conn.execute(
            """update jobs set retry_count = $2, queued_at = now() - interval '2 hours'
                where id = $1""",
            job_id, MAX_RESTARTS,
        )
    return job_id


async def test_runner_backfills_rejection_saves_final_windows_and_charges_once(
    db_pool,
    account,
    offline_pipeline,
):
    job_id = await new_job(db_pool, account)
    await runner.run_job(db_pool, job_id)
    async with db_pool.acquire() as conn:
        job = await conn.fetchrow("select * from jobs where id = $1", job_id)
        assert job["status"] == "completed", job["error_message"]
        assert (job["credits_estimated"], job["credits_charged"]) == (2, 2)
        assert job["duration_seconds"] == 121
        clips = await conn.fetch(
            "select * from clips where job_id = $1 order by idx", job_id
        )
        assert len(clips) == 2
        assert [row["idx"] for row in clips] == [0, 1]
        assert all(job["worker_id"] in row["r2_key"] for row in clips)
        for clip, call in zip(clips, offline_pipeline[1:], strict=True):
            assert (
                float(clip["start_seconds"])
                == call["prepared"].edl.shots[0].source_in_ms / 1000
            )
        assert await conn.fetchval("select sum(delta) from credit_ledger") == 8
    await runner.run_job(db_pool, job_id)
    assert len(offline_pipeline) == 3


async def new_trial_account(pool, *, clips=1):
    user_id = uuid4()
    async with pool.acquire() as conn:
        # The one setting of the free trial's size.
        await conn.execute(
            "update plan_definitions set credits_per_period = $1 where code = 'trial'", clips
        )
        await conn.execute(
            """insert into auth.users (id, email, email_confirmed_at)
               values ($1, 'trial.preview@tests.clipsfactory.app', now())""",
            user_id,
        )
        campaign_id = await conn.fetchval(
            "insert into campaigns (user_id, name) values ($1, 'Trial') returning id", user_id
        )
    return user_id, campaign_id


@pytest.mark.parametrize(("trial_size", "delivered"), [(1, 1), (3, 2)])
async def test_only_a_trial_clip_is_published_with_its_preview(
    db_pool, account, offline_pipeline, monkeypatch, trial_size, delivered
):
    """The video asks for two clips; the trial makes as many as it was given."""
    stored: dict[str, bytes] = {}

    def store(path, key, *_args):
        stored[key] = Path(path).read_bytes()
        return len(stored[key])

    async def preview(clip_path, preview_path):
        Path(preview_path).write_bytes(b"marked: " + Path(clip_path).read_bytes())

    monkeypatch.setattr(clip_store, "upload_file", store)
    monkeypatch.setattr(runner, "render_trial_preview", preview)
    trial = await new_trial_account(db_pool, clips=trial_size)
    keys = {}
    for owner in (trial, account):
        job_id = await new_job(db_pool, owner)
        await runner.run_job(db_pool, job_id)
        async with db_pool.acquire() as conn:
            keys[owner] = await conn.fetch(
                "select r2_key, preview_r2_key from clips where job_id = $1 order by idx", job_id
            )
        offline_pipeline.clear()
    assert (len(keys[trial]), len(keys[account])) == (delivered, 2)
    for clip in keys[trial]:
        assert clip["preview_r2_key"] == clip["r2_key"].removesuffix(".mp4") + ".preview.mp4"
        assert stored[clip["preview_r2_key"]] == b"marked: " + stored[clip["r2_key"]]
    assert [clip["preview_r2_key"] for clip in keys[account]] == [None, None]


async def test_a_trial_clip_without_its_preview_is_not_published(
    db_pool, offline_pipeline, monkeypatch
):
    """Nobody could watch it; and it is our failure, so the trial is not used."""
    monkeypatch.setattr(
        runner, "render_trial_preview", AsyncMock(side_effect=RuntimeError("no preview"))
    )
    user_id, campaign_id = await new_trial_account(db_pool)
    job_id = await new_job(db_pool, (user_id, campaign_id))
    await runner.run_job(db_pool, job_id)
    async with db_pool.acquire() as conn:
        job = await conn.fetchrow("select * from jobs where id = $1", job_id)
        assert (job["status"], job["error_code"]) == ("failed", "internal_error")
        assert await conn.fetchval("select count(*) from clips") == 0
        assert await conn.fetchval(
            "select trial_used from trial_entitlements where user_id = $1", user_id
        ) is False


async def test_all_rejected_renders_refund_full_reservation(
    db_pool, account, offline_pipeline, monkeypatch
):
    monkeypatch.setattr(
        runner, "render_prepared_candidate", AsyncMock(side_effect=ClipRejected("QC"))
    )
    job_id = await new_job(db_pool, account)
    await runner.run_job(db_pool, job_id)
    async with db_pool.acquire() as conn:
        job = await conn.fetchrow("select * from jobs where id = $1", job_id)
        assert job["status"] == "failed"
        assert job["error_code"] == "render_qc_failed"
        assert await conn.fetchval("select sum(delta) from credit_ledger") == 10
        assert await conn.fetchval("select count(*) from clips") == 0


async def test_a_bug_on_one_passage_does_not_cost_the_whole_video(
    db_pool, account, offline_pipeline, monkeypatch
):
    render = runner.render_prepared_candidate

    async def broken_on_the_second_passage(**kwargs):
        if kwargs["out_path"].endswith("clip_1.mp4"):
            raise KeyError("a case nobody met before")
        return await render(**kwargs)

    offline_pipeline.append("the fixture rejects its first render; not this time")
    monkeypatch.setattr(runner, "render_prepared_candidate", broken_on_the_second_passage)
    job_id = await new_job(db_pool, account)
    await runner.run_job(db_pool, job_id)
    async with db_pool.acquire() as conn:
        job = await conn.fetchrow("select * from jobs where id = $1", job_id)
        clips = await conn.fetch("select idx from clips where job_id = $1 order by idx", job_id)
    assert (job["status"], job["error_code"]) == ("completed", None)
    assert [clip["idx"] for clip in clips] == [0, 1]


async def test_our_bug_is_not_blamed_on_the_quality_of_the_video(
    db_pool, account, offline_pipeline, monkeypatch
):
    """render_qc_failed counts against a free trial, internal_error does not."""
    monkeypatch.setattr(
        runner, "render_prepared_candidate", AsyncMock(side_effect=KeyError("ours"))
    )
    job_id = await new_job(db_pool, account)
    await runner.run_job(db_pool, job_id)
    async with db_pool.acquire() as conn:
        job = await conn.fetchrow("select * from jobs where id = $1", job_id)
        assert (job["status"], job["error_code"]) == ("failed", "internal_error")
        assert await conn.fetchval("select sum(delta) from credit_ledger") == 10


async def test_canceled_attempt_refunds_requeues_and_propagates(
    db_pool, account, offline_pipeline, monkeypatch
):
    started = asyncio.Event()

    async def stalled_transcription(*args, **kwargs):
        started.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(runner, "transcribe", stalled_transcription)
    job_id = await new_job(db_pool, account)
    task = asyncio.create_task(runner.run_job(db_pool, job_id))
    reached = asyncio.create_task(started.wait())
    # No clock here: a busy machine takes more than three seconds to get this far.
    await asyncio.wait({task, reached}, return_when=asyncio.FIRST_COMPLETED)
    reached.cancel()
    assert started.is_set(), "the video ended before its transcription began"
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    async with db_pool.acquire() as conn:
        assert await conn.fetchval("select status::text from jobs where id = $1", job_id) == "queued"
        assert await conn.fetchval("select sum(delta) from credit_ledger") == 10


EMPTY_KEY = ProviderError(
    'openrouter 402: {"error": {"message": "Insufficient credits. Add more using '
    'https://openrouter.ai/settings/credits", "code": 402}}',
    kind="http",
    status_code=402,
)


def nothing_internal_in(*said):
    """jobs.error_message and the ledger notes are readable by the customer."""
    readable = " ".join(str(text) for text in said).lower()
    for internal in ("openrouter", "http", "yt-dlp", "/users/", "402", "401", "503", "timeout"):
        assert internal not in readable


async def after_its_last_attempt(db_pool, account):
    """The job, its number of clips, the credits left and the notes of the ledger."""
    job_id = await new_job_on_its_last_attempt(db_pool, account)
    await runner.run_job(db_pool, job_id)
    async with db_pool.acquire() as conn:
        return (
            await conn.fetchrow("select * from jobs where id = $1", job_id),
            await conn.fetchval("select count(*) from clips where job_id = $1", job_id),
            await conn.fetchval("select sum(delta) from credit_ledger"),
            await conn.fetchval("select string_agg(note, ' ') from credit_ledger"),
        )


SILENT_TOO_LONG = ProviderError("timeout: 90 s", kind="timeout")


@pytest.mark.parametrize(
    ("stage", "error", "code"),
    [
        ("transcribe", TranscriptionHTTPError(503), "provider_unavailable"),
        ("_run_simple_path", SILENT_TOO_LONG, "provider_unavailable"),
        ("_run_simple_path", RuntimeError("no such file: /Users/someone/work"), "internal_error"),
        (
            "yt_dlp_download",
            YtDlpError(
                "[unknown] yt-dlp: unable to write /Users/someone/work/source.mp4",
                category="unknown",
            ),
            "download_failed",
        ),
        ("yt_dlp_download", video_not_finished(), "video_not_finished"),
    ],
)
async def test_a_failure_is_refunded_and_keeps_its_details_in_the_log(
    db_pool, account, offline_pipeline, monkeypatch, stage, error, code
):
    """The provider answers the others: whatever happened comes from this video."""
    monkeypatch.setattr(runner, "provider_answers", AsyncMock(return_value=True))
    monkeypatch.setattr(runner, stage, AsyncMock(side_effect=error))
    job, clips, balance, notes = await after_its_last_attempt(db_pool, account)
    assert (job["status"], job["error_code"]) == ("failed", code)
    assert (clips, balance) == (0, 10)
    nothing_internal_in(job["error_message"], notes)


@pytest.mark.parametrize(
    ("stage", "error"),
    [
        ("transcribe", TranscriptionHTTPError(402)),
        ("transcribe", TranscriptionHTTPError(503)),
        ("_run_simple_path", EMPTY_KEY),
        (
            "_run_simple_path",
            ProviderError("openrouter 401: revoked", kind="http", status_code=401),
        ),
        ("_run_simple_path", SILENT_TOO_LONG),
    ],
)
async def test_a_video_that_waits_for_the_provider_costs_nothing_and_says_nothing_of_it(
    db_pool, account, offline_pipeline, monkeypatch, stage, error
):
    """The provider answers nobody: the video stays in the queue, even on its last attempt."""
    monkeypatch.setattr(runner, "provider_answers", AsyncMock(return_value=False))
    monkeypatch.setattr(runner, stage, AsyncMock(side_effect=error))
    job, clips, balance, notes = await after_its_last_attempt(db_pool, account)
    assert (job["status"], job["error_code"], job["credits_charged"]) == ("queued", None, None)
    assert (clips, balance) == (0, 10)
    nothing_internal_in(job["error_message"], notes)


OUTAGE = ProviderError("openrouter 503", kind="http", status_code=503)


@pytest.mark.parametrize(
    ("answers", "to_others", "end"),
    [
        # An unpaid key needs no question: nobody is answered.
        pytest.param([EMPTY_KEY], True, "queued", id="key-empty"),
        pytest.param([None, EMPTY_KEY], True, "queued", id="key-empties-halfway"),
        pytest.param([OUTAGE], False, "queued", id="outage"),
        pytest.param([OUTAGE], True, "failed", id="no-answer-for-this-video-only"),
        pytest.param([OUTAGE, None], True, "completed", id="one-call-lost"),
        pytest.param(
            [ProviderError("not JSON", kind="parse")], True, "completed", id="unusable-answers"
        ),
    ],
)
async def test_clips_nobody_could_look_at_are_not_sold(
    db_pool, account, offline_pipeline, monkeypatch, answers, to_others, end
):
    """Framing and doubled captions depend on this look at the picture."""
    monkeypatch.setattr(runner, "provider_answers", AsyncMock(return_value=to_others))
    seen = []

    async def look(**_kwargs):
        answer = answers[min(len(seen), len(answers) - 1)]
        seen.append(answer)
        if answer is not None:
            raise answer
        return LLMCallResult(payload={"decor": "studio", "person_visible": True})

    monkeypatch.setattr(runner, "deep_vision_for_arc", vision.deep_vision_for_arc)
    monkeypatch.setattr(
        vision, "_extract_segment_frames", AsyncMock(return_value=["frame.jpg"])
    )
    monkeypatch.setattr(vision, "_load_images", lambda _paths: [ImageInput(bytes_jpeg=b"jpeg")])
    monkeypatch.setattr(
        runner, "_provider_pair", lambda: (SimpleNamespace(name="offline", vision_json=look), None)
    )
    job, clips, balance, notes = await after_its_last_attempt(db_pool, account)
    assert job["status"] == end
    assert (clips, balance) == ((2, 8) if end == "completed" else (0, 10))
    assert job["error_code"] == ("provider_unavailable" if end == "failed" else None)
    nothing_internal_in(job["error_message"], notes)


async def test_montage_row_stores_edited_duration_and_arc_reasons(
    db_pool, account, offline_pipeline, monkeypatch
):
    words = runner.transcribe.return_value.words
    montage = StoryArc(
        "Bet and result",
        "setup_payoff",
        [
            ArcSegmentSpec("setup", 1.0, 9.45, " ".join(w.word for w in words[2:19])),
            ArcSegmentSpec("payoff", 61.0, 69.45, " ".join(w.word for w in words[122:139])),
        ],
        "Complete promise and payoff",
        90,
        "low",
        link_reason="The second moment answers the first",
        campaign_fit_reason="The audience asked for the result",
    )
    monkeypatch.setattr(runner, "_run_simple_path", AsyncMock(return_value=[montage]))

    async def render(**kwargs):
        output = Path(kwargs["out_path"])
        output.write_bytes(b"mock rendered bytes")
        manifest = output.with_suffix(".manifest.json")
        manifest.write_text("{}")
        return SimpleNamespace(rendered_duration_seconds=16.9, manifest_path=str(manifest))

    monkeypatch.setattr(runner, "render_prepared_candidate", render)
    job_id = await new_job(db_pool, account)
    await runner.run_job(db_pool, job_id)
    async with db_pool.acquire() as conn:
        clip = await conn.fetchrow("select * from clips where job_id = $1", job_id)
    assert clip is not None
    segments = json.loads(clip["segments"])
    assert len(segments) == 2
    edited = sum(s["end"] - s["start"] for s in segments)
    assert abs(float(clip["duration_seconds"]) - edited) < 0.002
    assert float(clip["duration_seconds"]) < 20  # not the 60 s source span
    assert {s["link_reason"] for s in segments} == {"The second moment answers the first"}
    assert {s["campaign_fit_reason"] for s in segments} == {"The audience asked for the result"}


async def test_download_failure_category_reaches_the_job_error(
    db_pool, account, offline_pipeline, monkeypatch
):
    async def refuse(url, workdir, *, max_minutes):
        raise YtDlpError(
            "[login_required] yt-dlp: Sign in to confirm your age",
            category="login_required",
            stderr_tail="ERROR: Sign in to confirm your age",
        )

    monkeypatch.setattr(runner, "yt_dlp_download", refuse)
    job_id = await new_job(db_pool, account)
    await runner.run_job(db_pool, job_id)
    async with db_pool.acquire() as conn:
        job = await conn.fetchrow("select * from jobs where id = $1", job_id)
    assert job["status"] == "failed"
    assert job["error_code"] == "download_failed"
    assert job["error_message"].startswith("[login_required] ")


async def test_judge_verdict_is_stored_with_the_clip_and_never_blocks(
    db_pool, account, offline_pipeline, monkeypatch
):
    settings = runner.get_settings().model_copy(
        update={"clip_judge_enabled": True, "openrouter_api_key": "test-key"}
    )
    monkeypatch.setattr(runner, "get_settings", lambda: settings)
    verdicts = iter([
        {"mode": "observation_only", "status": "ok", "publishable": False,
         "reason": "Ends mid-sentence.", "tokens_in": 10, "tokens_out": 2},
        {"mode": "observation_only", "status": "failed", "error_type": "ClipJudgeError"},
    ])
    monkeypatch.setattr(
        runner, "_advisory_clip_verdict", AsyncMock(side_effect=lambda *a, **k: next(verdicts))
    )
    manifests = []

    async def render(**kwargs):
        if len(manifests) == 0 and not hasattr(render, "rejected"):
            render.rejected = True
            raise ClipRejected("test: rejected first candidate")
        output = Path(kwargs["out_path"])
        output.write_bytes(b"mock rendered bytes")
        manifest = output.with_suffix(".manifest.json")
        manifest.write_text("{}")
        manifests.append(manifest)
        return SimpleNamespace(rendered_duration_seconds=14.45, manifest_path=str(manifest))

    monkeypatch.setattr(runner, "render_prepared_candidate", render)
    job_id = await new_job(db_pool, account)
    await runner.run_job(db_pool, job_id)
    async with db_pool.acquire() as conn:
        job = await conn.fetchrow("select * from jobs where id = $1", job_id)
        clips = await conn.fetch("select * from clips where job_id = $1 order by idx", job_id)
    assert job["status"] == "completed", job["error_message"]
    assert len(clips) == 2  # a negative verdict and a failed judge deliver anyway
    first, second = (json.loads(c["segments"])[0]["judge"] for c in clips)
    assert first["publishable"] is False and first["status"] == "ok"
    assert second == {"mode": "observation_only", "status": "failed",
                      "error_type": "ClipJudgeError"}


async def test_transcription_failure_has_its_own_code_and_refunds(
    db_pool, account, offline_pipeline, monkeypatch
):
    monkeypatch.setattr(
        runner, "transcribe",
        AsyncMock(side_effect=RuntimeError("openrouter_transcription_http_503")),
    )
    job_id = await new_job(db_pool, account)
    await runner.run_job(db_pool, job_id)
    await runner.run_job(db_pool, job_id)  # the queue delivers it twice: one refund
    async with db_pool.acquire() as conn:
        job = await conn.fetchrow("select * from jobs where id = $1", job_id)
        ledger = await conn.fetch(
            "select delta, reason from credit_ledger where job_id = $1 order by created_at", job_id
        )
    assert (job["status"], job["error_code"], job["failed_step"]) == (
        "failed", "transcription_failed", "transcribe")
    nothing_internal_in(job["error_message"])
    assert job["credits_charged"] == 0
    assert sorted(r["reason"] for r in ledger) == ["job_debit", "job_refund"]
    assert sum(r["delta"] for r in ledger) == 0


async def test_a_ninety_minute_source_on_a_sixty_minute_plan_costs_nothing(
    db_pool, account, offline_pipeline, monkeypatch
):
    paid = AsyncMock(side_effect=AssertionError("no paid step above the plan limit"))
    monkeypatch.setattr(runner, "transcribe", paid)
    monkeypatch.setattr(runner, "probe_duration_seconds", AsyncMock(return_value=5400.0))
    job_id = await new_job(db_pool, account)
    async with db_pool.acquire() as conn:
        await conn.execute(
            """update plan_definitions set max_video_minutes = 60 where code =
               (select plan_code from subscriptions where user_id = $1 limit 1)""", account[0])
    try:
        await runner.run_job(db_pool, job_id)
        async with db_pool.acquire() as conn:
            job = await conn.fetchrow("select * from jobs where id = $1", job_id)
            entries = await conn.fetchval(
                "select count(*) from credit_ledger where job_id = $1", job_id)
    finally:
        async with db_pool.acquire() as conn:
            await conn.execute(
                """update plan_definitions set max_video_minutes = 30 where code =
                   (select plan_code from subscriptions where user_id = $1 limit 1)""", account[0])
    # The job page reads the limit from this exact sentence.
    assert job["error_code"] == "video_too_long"
    assert job["error_message"] == "Video exceeds the 60 minute plan limit."
    assert entries == 0 and paid.await_count == 0
