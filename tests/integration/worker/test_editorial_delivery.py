"""SELECTION_METHOD=editorial end to end on PostgreSQL, with fake models.

Selection answers phrase IDs, the audit approves or rejects, overlapping and
rejected candidates are skipped, a second round receives the feedback, and
each delivered clip keeps its editorial record. Media steps are mocked; no
paid call is made.
"""

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from app.models import ArcSegmentSpec, StoryArc, Transcript, TranscriptSentence, TranscriptWord
from app.pipeline import clip_store, editorial, runner
from app.pipeline.phrases import build_phrases
from app.providers.base import LLMCallResult

pytestmark = pytest.mark.asyncio

SENTENCE_WORDS = 6  # 3 s per sentence at 0.5 s per word


def _transcript(sentences=48, punctuated=True):
    words, segments, t = [], [], 0.0
    for s in range(sentences):
        start = t
        tokens = [f"mot{s}x{k}" for k in range(SENTENCE_WORDS)]
        for k, token in enumerate(tokens):
            last = k == SENTENCE_WORDS - 1
            words.append(TranscriptWord(token + ("." if last and punctuated else ""),
                                        t, t + 0.45))
            t += 0.5
        text = " ".join(tokens) + ("." if punctuated else "")
        segments.append(TranscriptSentence(text, start, t - 0.05))
    return Transcript(" ".join(s.text for s in segments), words, language="fr",
                      sentences=segments, asr_backend="openrouter")


class FakeModels:
    """chat_json answers by prompt; records every request."""

    name = "openrouter"

    def __init__(self, selections, audits):
        self.selections, self.audits, self.calls = list(selections), list(audits), []

    async def chat_json(self, *, model, system, user, max_tokens=4096, temperature=0.2,
                        reasoning_effort=None):
        self.calls.append({"system": system, "user": user, "max_tokens": max_tokens,
                           "reasoning_effort": reasoning_effort})
        if system.startswith("Tu es un monteur éditorial senior"):
            payload = self.selections.pop(0)
        elif system.startswith("Tu es le responsable éditorial exigeant"):
            payload = self.audits.pop(0)
        else:  # pragma: no cover - any other text call is a test failure
            raise AssertionError("unexpected text call")
        return LLMCallResult(payload=payload, tokens_in=1000, tokens_out=200, model=model)


def _candidate(title, a, b):
    return {"title": title, "hook": f"Hook {title}", "rationale": f"Why {title}",
            "opening_complete": True, "payoff_complete": True, "editorial_score": 80,
            "segments": [{"from_phrase": a, "to_phrase": b}]}


def _review(cid, approved, score=85):
    return {"candidate_id": cid, "approved": approved, "score": score, "hook_score": 3,
            "reasons": [] if approved else ["accroche sans contexte"], "explanation": "x"}


@pytest.fixture
def editorial_pipeline(monkeypatch, tmp_path):
    settings = runner.get_settings().model_copy(
        update={"worker_tmp_dir": str(tmp_path), "selection_method": "editorial"}
    )
    monkeypatch.setattr(runner, "get_settings", lambda: settings)
    monkeypatch.setattr(runner.analytics, "fire_and_forget", lambda coroutine: coroutine.close())
    monkeypatch.setattr(runner, "_validate_url", AsyncMock())

    async def download(url, workdir, *, max_minutes):
        path = Path(workdir) / "source.mp4"
        path.write_bytes(b"source fixture; media stages are mocked in this database test")
        return str(path)

    monkeypatch.setattr(runner, "yt_dlp_download", download)
    monkeypatch.setattr(runner, "fetch_page_info", AsyncMock(return_value={}))
    monkeypatch.setattr(runner, "fetch_audience_heatmap", AsyncMock(return_value=None))
    monkeypatch.setattr(runner, "fetch_source_language", AsyncMock(return_value="fr"))
    monkeypatch.setattr(runner, "probe_duration_seconds", AsyncMock(return_value=150.0))
    monkeypatch.setattr(runner, "deep_vision_for_arc", AsyncMock(return_value=([], 0, 0)))
    monkeypatch.setattr(runner, "_guard_black_open", AsyncMock(return_value=True))
    renders = []

    async def render(**kwargs):
        renders.append(kwargs)
        output = Path(kwargs["out_path"])
        output.write_bytes(b"mock rendered bytes")
        manifest = output.with_suffix(".manifest.json")
        manifest.write_text(json.dumps({"editorial": kwargs["extra_manifest"].get("editorial")}))
        return SimpleNamespace(rendered_duration_seconds=24.0, manifest_path=str(manifest))

    monkeypatch.setattr(runner, "render_prepared_candidate", render)
    monkeypatch.setattr(clip_store, "upload_file", lambda path, *args: Path(path).stat().st_size)
    from app.pipeline import job_artifacts

    checkpoints = {}

    async def checkpoint(ctx, stage, payload):
        checkpoints[stage] = payload
        return stage

    monkeypatch.setattr(runner, "checkpoint_job", checkpoint)
    monkeypatch.setattr(job_artifacts, "upload_file", lambda path, *args: 0)
    return SimpleNamespace(renders=renders, checkpoints=checkpoints, monkeypatch=monkeypatch)


async def _job(pool, account, target=2):
    async with pool.acquire() as conn:
        return str(await conn.fetchval(
            """insert into jobs (user_id, campaign_id, source_url, target_clip_count,
               credits_estimated) values ($1, $2, 'https://youtu.be/test', $3, 1) returning id""",
            *account, target,
        ))


async def test_editorial_rounds_deliver_audited_clips_with_their_record(
    db_pool, account, editorial_pipeline
):
    transcript = _transcript()
    editorial_pipeline.monkeypatch.setattr(
        runner, "transcribe", AsyncMock(return_value=transcript)
    )
    models = FakeModels(
        selections=[
            {"candidates": [_candidate("A", 0, 7), _candidate("B", 10, 17),
                            _candidate("C", 2, 9), _candidate("D", 30, 999)]},
            {"candidates": [_candidate("E", 20, 27)]},
        ],
        audits=[
            {"reviews": [_review(0, True, 90), _review(1, False, 40), _review(2, True, 80)]},
            {"reviews": [_review(0, True, 88)]},
        ],
    )
    editorial_pipeline.monkeypatch.setattr(runner, "_provider_pair", lambda: (models, None))
    job_id = await _job(db_pool, account)
    await runner.run_job(db_pool, job_id)

    async with db_pool.acquire() as conn:
        job = await conn.fetchrow("select * from jobs where id = $1", job_id)
        clips = await conn.fetch("select * from clips where job_id = $1 order by idx", job_id)
    assert job["status"] == "completed", job["error_message"]
    assert [c["title"] for c in clips] == ["A", "E"]
    records = [json.loads(c["segments"])[0]["editorial"] for c in clips]
    assert [r["round"] for r in records] == [1, 2]
    assert records[0]["phrase_spans"] == [[0, 7]] and records[0]["audit"]["score"] == 90
    assert json.loads(clips[0]["score_breakdown"]) == {"editorial_audit": 90, "hook": 75}
    # The compiled edit kept exactly the chosen words, and duration is the edit.
    phrases = build_phrases(transcript)
    first = editorial_pipeline.renders[0]["prepared"].edl.shots[0]
    assert (first.from_word_id, first.to_word_id) == (phrases[0].from_word, phrases[7].to_word)
    assert 22 <= float(clips[0]["duration_seconds"]) <= 26
    # Round 2 was told what to keep and what failed.
    feedback = json.loads(json.loads(models.calls[2]["user"].removesuffix(
        "\nReturn JSON object only."))["feedback"])
    assert feedback["keep_and_do_not_repeat"][0]["segments"] == [{"from_phrase": 0,
                                                                   "to_phrase": 7}]
    reasons = {r["reason"] for r in feedback["previous_rejections"]}
    assert {"invalid_phrase_ids", "audit_rejected", "repeats_a_kept_clip"} <= reasons
    report = editorial_pipeline.checkpoints["editorial"]["report"]
    assert report["rounds"][0]["invalid"] == {"invalid_phrase_ids": 1}
    assert report["rounds"][0]["skipped"] == {"audit_rejected": 1, "repeats_a_kept_clip": 1}
    assert report["clips"] == 2 and report["renders"] == 2
    # Both editorial calls set the model's thinking level.
    assert [c["reasoning_effort"] for c in models.calls] == ["medium", "low", "medium", "low"]
    # Round 2 asks for at most twice the missing clips (target 2, 1 kept).
    payload = models.calls[2]["user"].removesuffix(editorial.USER_SUFFIX)
    assert json.loads(json.loads(payload)["feedback"])["max_new_candidates"] == 2
    # The selection prompt never contains a second: phrases, durations, flags only.
    phrases_sent = json.loads(models.calls[0]["user"].removesuffix(
        "\nReturn JSON object only."))["phrases"]
    assert phrases_sent.startswith("P0 [")
    assert "; terminal=True; clock_valid=True] mot0x0 mot0x1" in phrases_sent.splitlines()[0]


async def test_unpunctuated_transcript_falls_back_to_the_legacy_selection(
    db_pool, account, editorial_pipeline
):
    transcript = _transcript(punctuated=False)
    editorial_pipeline.monkeypatch.setattr(
        runner, "transcribe", AsyncMock(return_value=transcript)
    )
    legacy_arc = StoryArc(
        "Legacy", "continuous",
        [ArcSegmentSpec("single", 1.0, 15.45, " ".join(
            w.word for w in transcript.words if 1.0 <= w.start < 15.45))],
        "Complete passage", 90, "low",
    )
    editorial_pipeline.monkeypatch.setattr(
        runner, "_run_simple_path", AsyncMock(return_value=[legacy_arc])
    )
    models = FakeModels(selections=[], audits=[])
    editorial_pipeline.monkeypatch.setattr(runner, "_provider_pair", lambda: (models, None))
    job_id = await _job(db_pool, account, target=1)
    await runner.run_job(db_pool, job_id)
    async with db_pool.acquire() as conn:
        clips = await conn.fetch("select * from clips where job_id = $1", job_id)
    assert [c["title"] for c in clips] == ["Legacy"]
    assert models.calls == []  # no editorial call on an unpunctuated transcript


async def test_a_failed_reselection_round_keeps_the_clips_already_delivered(
    db_pool, account, editorial_pipeline
):
    from app.providers.base import ProviderError

    transcript = _transcript()
    editorial_pipeline.monkeypatch.setattr(
        runner, "transcribe", AsyncMock(return_value=transcript)
    )

    class Flaky(FakeModels):
        async def chat_json(self, **kwargs):
            if len(self.calls) == 2:  # the round-2 selection
                self.calls.append(kwargs)
                raise ProviderError("response truncated (finish_reason=length)",
                                    kind="truncated")
            return await super().chat_json(**kwargs)

    models = Flaky(
        selections=[{"candidates": [_candidate("A", 0, 7)]}],
        audits=[{"reviews": [_review(0, True, 90)]}],
    )
    editorial_pipeline.monkeypatch.setattr(runner, "_provider_pair", lambda: (models, None))
    job_id = await _job(db_pool, account, target=2)
    await runner.run_job(db_pool, job_id)
    async with db_pool.acquire() as conn:
        job = await conn.fetchrow("select * from jobs where id = $1", job_id)
        clips = await conn.fetch("select * from clips where job_id = $1", job_id)
    assert job["status"] == "completed", job["error_message"]
    assert [c["title"] for c in clips] == ["A"]
    report = editorial_pipeline.checkpoints["editorial"]["report"]
    assert report["rounds"][-1] == {"round": 2, "failed": "select:truncated"}


async def test_a_failed_first_selection_fails_the_job_with_its_own_code(
    db_pool, account, editorial_pipeline
):
    from app.providers.base import ProviderError

    editorial_pipeline.monkeypatch.setattr(
        runner, "transcribe", AsyncMock(return_value=_transcript())
    )

    class Cut(FakeModels):
        async def chat_json(self, **kwargs):
            raise ProviderError("the answer was cut", kind="truncated")

    editorial_pipeline.monkeypatch.setattr(
        runner, "_provider_pair", lambda: (Cut([], []), None)
    )
    job_id = await _job(db_pool, account)
    await runner.run_job(db_pool, job_id)
    async with db_pool.acquire() as conn:
        job = await conn.fetchrow("select * from jobs where id = $1", job_id)
    assert job["status"] == "failed"
    assert job["error_code"] == "editorial_selection_failed"


async def test_an_empty_later_round_ends_the_rounds_without_another_call(
    db_pool, account, editorial_pipeline
):
    editorial_pipeline.monkeypatch.setattr(
        runner, "transcribe", AsyncMock(return_value=_transcript())
    )
    models = FakeModels(
        selections=[{"candidates": [_candidate("A", 0, 7)]}, {"candidates": []},
                    {"candidates": [_candidate("never asked", 20, 27)]}],
        audits=[{"reviews": [_review(0, True, 90)]}],
    )
    editorial_pipeline.monkeypatch.setattr(runner, "_provider_pair", lambda: (models, None))
    job_id = await _job(db_pool, account, target=3)
    await runner.run_job(db_pool, job_id)
    async with db_pool.acquire() as conn:
        job = await conn.fetchrow("select * from jobs where id = $1", job_id)
    assert job["status"] == "completed", job["error_message"]
    assert len(models.calls) == 3  # select, audit, select (empty): no third round
    report = editorial_pipeline.checkpoints["editorial"]["report"]
    assert report["rounds"][-1]["round"] == 2 and report["rounds"][-1]["proposed"] == 0
