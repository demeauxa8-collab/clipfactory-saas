"""The door of the editor: each question to its model, and nothing paid for twice. No network."""

import asyncio
import json
from types import SimpleNamespace

import pytest
from structlog.testing import capture_logs

from app.models import JobContext
from app.pipeline.job_memory import JobMemory
from app.pipeline.model_trace import initialize_trace
from app.pipeline.v4 import door as doors
from app.pipeline.v4 import run
from app.pipeline.v4.door import Door
from app.providers.base import LLMCallResult, ProviderError
from app.settings import get_settings

SETTINGS = SimpleNamespace(
    editor_model="maker/calm", editor_opening_model="maker/bold", campaign_model="maker/curious"
)


class Provider:
    """Answers with the number of the question, or raises what it was given."""

    name = "openrouter"

    def __init__(self, *failures):
        self.failures = list(failures)
        self.asked = []

    async def think_json(self, **question):
        self.asked.append(question)
        if self.failures and (failure := self.failures.pop(0)):
            raise failure
        return LLMCallResult(
            payload={"n": len(self.asked)}, tokens_in=90, tokens_out=10, model=question["model"],
            cost_usd=0.02, links=("https://example.com/a",),
        )


def failure(status=None, kind="http", cost=0.0):
    exc = ProviderError("no", kind=kind, status_code=status)
    exc.cost_usd = cost
    return exc


@pytest.fixture
def ctx(tmp_path):
    return JobContext(
        job_id="job", user_id="user", campaign={}, source_url="https://youtu.be/abcdefghijk",
        target_clip_count=1, workdir=str(tmp_path / "attempt"),
        model_trace=initialize_trace(get_settings()),
    )


@pytest.fixture
def open_door(ctx, tmp_path):
    def opened(provider, waits=(0, 0, 0)):
        return Door(ctx, JobMemory(tmp_path / "memory"), provider, SETTINGS, waits=waits)

    return opened


def ask(door, step=run.CUT, text="a clip"):
    return asyncio.run(door.editor(step, "the rules", text, "1a"))


def test_the_beginning_of_a_clip_has_its_own_model(open_door):
    provider = Provider()
    door = open_door(provider)
    ask(door, run.OPENING)
    ask(door, run.IDEAS)
    first, then = provider.asked
    assert (first["model"], first["effort"], first["searches"]) == ("maker/bold", "high", 0)
    assert (then["model"], then["effort"], then["searches"]) == ("maker/calm", "medium", 0)
    assert first["max_tokens"] == run.OPENING.max_tokens
    assert (first["system"], first["user"]) == ("the rules", "a clip")


def test_the_campaign_reads_the_web_and_says_which_pages(open_door):
    provider = Provider()
    payload, links = asyncio.run(open_door(provider).campaign("the rules", "a page", True))
    assert payload == {"n": 1} and links == ("https://example.com/a",)
    assert provider.asked[0]["model"] == "maker/curious" and provider.asked[0]["searches"] > 0
    asyncio.run(open_door(provider).campaign("the rules", "a page", False))
    assert provider.asked[1]["searches"] == 0, "the same words without the web are another question"


def test_the_next_attempt_reads_its_answers_back_and_still_knows_their_price(open_door, ctx):
    provider = Provider()
    before = [ask(open_door(provider)), ask(open_door(provider), text="another")]
    assert (ctx.analysis_cost_usd, ctx.analysis_tokens) == (pytest.approx(0.04), 200)
    ctx.analysis_cost_usd = ctx.analysis_tokens = 0
    after = [ask(open_door(provider)), ask(open_door(provider), text="another")]
    assert after == before and len(provider.asked) == 2
    assert (ctx.analysis_cost_usd, ctx.analysis_tokens) == (pytest.approx(0.04), 200)


def test_a_question_asked_twice_gets_a_second_answer_then_both_are_read_back(open_door):
    provider = Provider()
    door = open_door(provider)
    before = [ask(door), ask(door)]
    assert before[0] != before[1]
    again = open_door(provider)
    assert [ask(again), ask(again)] == before and len(provider.asked) == 2


def test_a_provider_that_comes_back_costs_a_wait_not_an_answer(open_door, ctx):
    provider = Provider(failure(503, cost=0.01), failure(kind="timeout"), None)
    assert ask(open_door(provider)) == {"n": 3}
    assert ctx.analysis_cost_usd == pytest.approx(0.03), "a failed try is billed too"


@pytest.mark.parametrize(
    ("refusal", "tries"),
    [(failure(402), 1), (failure(400), 1), (failure(kind="parse"), 1), (failure(503), 4)],
)
def test_a_refusal_is_not_asked_again_and_an_outage_not_forever(open_door, refusal, tries):
    provider = Provider(*[refusal] * 9)
    with pytest.raises(ProviderError):
        ask(open_door(provider))
    assert len(provider.asked) == tries


def test_a_question_does_not_wait_past_its_patience(open_door, monkeypatch):
    monkeypatch.setattr(doors, "PATIENCE", 5.0)
    provider = Provider(*[failure(503)] * 9)
    with pytest.raises(ProviderError):
        ask(open_door(provider, waits=(0, 60)))
    assert len(provider.asked) == 2


def test_the_trace_of_the_job_names_the_model_of_each_stage(open_door, ctx):
    door = open_door(Provider())
    ask(door, run.OPENING)
    ask(door)
    stages = ctx.model_trace["stages"]
    assert [c["requested_model"] for c in stages["editor_opening"]["calls"]] == ["maker/bold"]
    assert [c["step"] for c in stages["editor"]["calls"]] == ["cut"]


def test_a_memory_that_cannot_be_written_or_read_is_no_reason_to_stop(open_door, tmp_path):
    (tmp_path / "memory").write_text("not a folder")
    provider = Provider()
    assert ask(open_door(provider)) == {"n": 1}
    assert ask(open_door(provider)) == {"n": 2}


def test_a_page_of_the_memory_cut_in_half_is_asked_again(open_door, tmp_path):
    provider = Provider()
    ask(open_door(provider))
    page = next((tmp_path / "memory").glob("*.json"))
    page.write_text(json.dumps({"payload": 1})[:-4])
    assert ask(open_door(provider)) == {"n": 2}


@pytest.mark.parametrize(
    "page",
    [
        {},
        [],
        "an answer",
        {"payload": {"n": 1}},
        {"payload": {"n": 1}, "links": None, "tokens": 100, "cost_usd": 0.02},
        {"payload": {"n": 1}, "links": [], "tokens": "many", "cost_usd": 0.02},
        {"payload": {"n": 1}, "links": [], "tokens": 100, "cost_usd": None},
    ],
)
def test_a_page_that_is_not_an_answer_is_asked_again_and_written_over(open_door, tmp_path, page):
    """Kept by another version of the door, or damaged: it stops no attempt, and not every one."""
    provider = Provider()
    ask(open_door(provider))
    next((tmp_path / "memory").glob("*.json")).write_text(json.dumps(page))
    with capture_logs() as said:
        assert ask(open_door(provider)) == {"n": 2}
    assert [line["event"] for line in said] == ["v4.answer_not_read"]
    assert ask(open_door(provider)) == {"n": 2} and len(provider.asked) == 2
