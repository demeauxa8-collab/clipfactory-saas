"""SELECTION_METHOD=montage end to end on PostgreSQL, with fake models.

The planner answers clause IDs, the judge scores the plans, unfaithful hooks
are never burned, and the compiled edit keeps each beat's exact words, in the
planned order, including a cold open that replays its line. Media steps are
mocked; no paid call is made.
"""

import json
from unittest.mock import AsyncMock

import pytest
from app.pipeline import montage_planner, runner
from app.providers.base import LLMCallResult
from test_editorial_delivery import _job, _transcript, editorial_pipeline  # noqa: F401

pytestmark = pytest.mark.asyncio


@pytest.fixture
def montage_pipeline(editorial_pipeline):  # noqa: F811
    settings = runner.get_settings().model_copy(update={"selection_method": "montage"})
    editorial_pipeline.monkeypatch.setattr(runner, "get_settings", lambda: settings)
    return editorial_pipeline


class FakeModels:
    """chat_json answers by prompt; records every request."""

    name = "openrouter"

    def __init__(self, plans, verdicts):
        self.plans, self.verdicts, self.calls = list(plans), list(verdicts), []

    async def chat_json(self, *, model, system, user, max_tokens=4096, temperature=0.2,
                        reasoning_effort=None):
        self.calls.append(json.loads(user.removesuffix(montage_planner.USER_SUFFIX)))
        if system.startswith("Tu es un monteur de clips courts"):
            payload = self.plans.pop(0)
        elif system.startswith("Tu es directeur éditorial"):
            payload = self.verdicts.pop(0)
        else:  # pragma: no cover - any other text call is a test failure
            raise AssertionError("unexpected text call")
        return LLMCallResult(payload=payload, tokens_in=1000, tokens_out=200, model=model)


def _board(title, *beats, pattern="recit_court", hooks=("Il a tout perdu",)):
    return {
        "pattern": pattern, "title": title, "why": f"Why {title}", "hooks": list(hooks),
        "beats": [{"role": "hook", "from": f"U{a:04d}", "to": f"U{b:04d}"} for a, b in beats],
    }


def _review(clip, *, verdict="faithful", meaning=True, alone=True, score=80):
    return {"clip": clip, "hooks": [{"n": 1, "verdict": verdict}], "keeps_meaning": meaning,
            "standalone": alone, "score": score, "reason": "x"}


async def _run(pool, account, pipeline, models, target):
    pipeline.monkeypatch.setattr(runner, "transcribe", AsyncMock(return_value=_transcript()))
    pipeline.monkeypatch.setattr(runner, "_provider_pair", lambda: (models, None))
    job_id = await _job(pool, account, target=target)
    await runner.run_job(pool, job_id)
    async with pool.acquire() as conn:
        job = await conn.fetchrow("select * from jobs where id = $1", job_id)
        clips = await conn.fetch("select * from clips where job_id = $1 order by idx", job_id)
    return job, clips


async def test_ranked_montages_are_rendered_in_their_planned_order(
    db_pool, account, montage_pipeline
):
    models = FakeModels(
        plans=[{"storyboards": [
            _board("Story", (1, 1), (4, 5), (8, 8), (11, 11)),
            _board("Cold open", (20, 20), (16, 17), (19, 20), pattern="ouverture_a_froid"),
            _board("Unknown clause", (1, 1), (99, 99)),
            _board("Changed meaning", (30, 31), (35, 36), (40, 40)),
        ]}],
        verdicts=[{"reviews": [
            _review(1, score=70), _review(2, verdict="invented", score=90),
            _review(3, meaning=False, score=95),
        ]}],
    )
    job, clips = await _run(db_pool, account, montage_pipeline, models, target=2)
    assert job["status"] == "completed", job["error_message"]
    # Best score first; the plan that bends the meaning is never rendered.
    assert [c["title"] for c in clips] == ["Cold open", "Story"]
    cold, story = montage_pipeline.renders
    words = [(s.from_word_id, s.to_word_id) for s in cold["prepared"].edl.shots]
    assert words == [(114, 119), (90, 101), (108, 119)]  # six words per clause
    assert {s.transition_out for s in cold["prepared"].edl.shots} == {"hard_cut"}
    # An invented hook is never burned; a faithful one is, for three seconds.
    assert cold["hook_text"] is None and clips[0]["hook_text"] is None
    assert story["hook_text"] == clips[1]["hook_text"] == "Il a tout perdu"
    assert story["hook_seconds"] == montage_planner.HOOK_SECONDS
    record = json.loads(clips[1]["segments"])[0]["montage"]
    assert record["method"] == "montage_v1" and record["pattern"] == "recit_court"
    assert [b["from"] for b in record["beats"]] == ["U0001", "U0004", "U0008", "U0011"]
    report = montage_pipeline.checkpoints["editorial"]["report"]
    assert report["rounds"][0]["rejected"] == {"unknown_unit": 1}
    assert (report["clips"], report["renders"], report["units"]) == (2, 2, 48)
    # The planner got numbered clauses and the campaign as data.
    assert models.calls[0]["episode"].startswith("U0001 [0.0-3.0] mot0x0")
    assert "[mot2x0" not in models.calls[1]["clips"].splitlines()[1]


async def test_a_second_round_fills_what_the_first_left_out(db_pool, account, montage_pipeline):
    models = FakeModels(
        plans=[{"storyboards": [_board("A", (1, 2), (5, 6), (9, 9))]},
               {"storyboards": [_board("A again", (1, 2), (5, 6), (9, 10)),
                                _board("B", (20, 21), (25, 26), (30, 30))]}],
        verdicts=[{"reviews": [_review(1)]}, {"reviews": [_review(1), _review(2)]}],
    )
    job, clips = await _run(db_pool, account, montage_pipeline, models, target=2)
    assert job["status"] == "completed", job["error_message"]
    assert [c["title"] for c in clips] == ["A", "B"]
    feedback = json.loads(models.calls[2]["feedback"])
    assert feedback["keep_and_do_not_repeat"][0]["title"] == "A"
    rounds = montage_pipeline.checkpoints["editorial"]["report"]["rounds"]
    assert rounds[1]["rejected"] == {"repeats_a_kept_clip": 1}


async def test_a_failed_first_plan_fails_the_job_with_its_own_code(
    db_pool, account, montage_pipeline
):
    from app.providers.base import ProviderError

    class Down(FakeModels):
        async def chat_json(self, **kwargs):
            raise ProviderError("openrouter 503", kind="http", status_code=503)

    job, _ = await _run(db_pool, account, montage_pipeline, Down([], []), target=2)
    assert (job["status"], job["error_code"]) == ("failed", "montage_plan_failed")
