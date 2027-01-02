"""The door of the editor: each question to its model, and nothing paid for twice. No network."""

import asyncio
import json
import random
from contextlib import suppress
from dataclasses import replace
from types import SimpleNamespace

import pytest
from structlog.testing import capture_logs
from test_v4_run import Distracted, M, Model, silent_about_o2

from app.models import JobContext
from app.pipeline.failures import account_refused, provider_unavailable
from app.pipeline.job_memory import JobMemory
from app.pipeline.model_trace import initialize_trace
from app.pipeline.v4 import door as doors
from app.pipeline.v4 import run
from app.pipeline.v4.asking import together
from app.pipeline.v4.door import Away, Door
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


@pytest.fixture(autouse=True)
def others(monkeypatch):
    """Whether the provider answers a question of a few words, and how often it was asked one."""
    seen = SimpleNamespace(answered=False, asked=0)

    async def provider_answers():
        seen.asked += 1
        return seen.answered

    monkeypatch.setattr(doors, "provider_answers", provider_answers)
    return seen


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


def test_a_writer_who_may_search_is_given_its_searches(open_door):
    provider = Provider()
    ask(open_door(provider), replace(run.IDEAS, web=True))
    assert provider.asked[0]["searches"] > 0


def test_an_answer_is_not_read_back_for_another_model(open_door, ctx, tmp_path):
    provider = Provider()
    before = ask(open_door(provider))
    # between two attempts of a video, the editor was given another model
    changed = SimpleNamespace(**{**vars(SETTINGS), "editor_model": "maker/new"})
    after = ask(Door(ctx, JobMemory(tmp_path / "memory"), provider, changed))
    assert [question["model"] for question in provider.asked] == ["maker/calm", "maker/new"]
    assert after != before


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


@pytest.mark.parametrize("useless", [failure(400), failure(kind="parse")])
def test_an_answer_of_no_use_is_not_asked_again(open_door, useless):
    provider = Provider(useless)
    with pytest.raises(ProviderError):
        ask(open_door(provider))
    assert len(provider.asked) == 1


@pytest.mark.parametrize(
    ("gone", "tries"),
    [(failure(402), 1), (failure(403), 1), (failure(503), 4), (failure(kind="timeout"), 4)],
)
def test_a_provider_that_answers_nobody_stops_the_attempt(open_door, gone, tries):
    """The job reads the cause: it knows that the video can be tried again, and for how long."""
    provider = Provider(*[gone] * 9)
    with pytest.raises(Away) as stopped:
        ask(open_door(provider))
    assert len(provider.asked) == tries
    assert provider_unavailable(stopped.value)
    assert account_refused(stopped.value) is (gone.status_code == 402)


@pytest.mark.parametrize(
    ("left_out", "tries"), [(failure(403), 1), (failure(503), 4), (failure(kind="timeout"), 4)]
)
def test_a_question_that_alone_gets_no_answer_is_left_out(open_door, others, left_out, tries):
    others.answered = True
    provider = Provider(*[left_out] * 9)
    with pytest.raises(ProviderError):
        ask(open_door(provider))
    assert (len(provider.asked), others.asked) == (tries, 1)


def test_a_video_stops_at_what_one_may_cost(open_door, ctx, monkeypatch):
    """For good: it is neither an outage, which would put it back in the queue, nor a question
    that the editor may do without. What it paid stays known."""
    monkeypatch.setattr(doors, "MOST_USD", 0.05)
    provider = Provider()
    door = open_door(provider)
    for clip in "abc":
        ask(door, text=clip)
    with pytest.raises(doors.Spent) as stopped:
        ask(door, text="d")
    assert ask(open_door(provider), text="a") == {"n": 1}, "what is paid for is still read"
    assert len(provider.asked) == 3
    assert not provider_unavailable(stopped.value) and not isinstance(stopped.value, ProviderError)
    assert ctx.analysis_cost_usd >= 0.06


def test_what_was_asked_with_the_last_dollar_is_counted(open_door, ctx, monkeypatch):
    """Its answer comes after the limit is met, and it is billed all the same."""
    monkeypatch.setattr(doors, "MOST_USD", 0.02)

    class Slow(Provider):
        async def think_json(self, **question):
            answer = await super().think_json(**question)
            await asyncio.sleep(0.01 * len(self.asked))
            return answer

    provider = Slow()
    door = open_door(provider)

    async def clip(text, later=0.0):
        await asyncio.sleep(later)
        return await door.editor(run.CUT, "the rules", text, "1a")

    async def all_at_once():
        await together(clip("a"), clip("b"), clip("c"), clip("d", later=0.02))

    with pytest.raises(doors.Spent):
        asyncio.run(all_at_once())
    assert len(provider.asked) == 3
    assert ctx.analysis_cost_usd == pytest.approx(0.06)


def test_an_unpaid_bill_is_never_a_question_left_out(open_door, others):
    """The few words of the other question may still be within what the account can pay."""
    others.answered = True
    with pytest.raises(Away):
        ask(open_door(Provider(failure(402))))
    assert others.asked == 0


def test_a_question_does_not_wait_past_its_patience(open_door, monkeypatch):
    monkeypatch.setattr(doors, "PATIENCE", 5.0)
    provider = Provider(*[failure(503)] * 9)
    with pytest.raises(Away):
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


def test_an_answer_that_came_after_a_silence_is_the_one_the_next_attempt_reads(open_door):
    """The editor asks the same words again when nobody answered. That answer is paid for once."""
    provider = Provider(failure(kind="parse"))
    door = open_door(provider)
    with pytest.raises(ProviderError):
        ask(door)
    kept = ask(door)
    assert ask(open_door(provider)) == kept and len(provider.asked) == 2


def test_two_who_wait_for_the_same_words_get_an_answer_each_even_when_a_third_had_none(open_door):
    class Slow(Provider):
        async def think_json(self, **question):
            mine = len(self.asked)
            await asyncio.sleep(0.01 * (2 - mine))  # the first to ask is the last to be answered
            return await super().think_json(**question)

    async def three(door):
        return await asyncio.gather(
            *(door.editor(run.CUT, "the rules", "a clip", "1a") for _ in range(3)),
            return_exceptions=True,
        )

    provider = Slow(None, failure(kind="parse"), None)
    door = open_door(provider)
    heard = [a for a in asyncio.run(three(door)) if not isinstance(a, ProviderError)]
    assert len(heard) == 2
    heard.append(ask(door))  # the editor asks again for the one who had none
    assert len(provider.asked) == 4 and heard[2] not in heard[:2]
    after = asyncio.run(three(open_door(provider)))
    assert sorted(a["n"] for a in after) == sorted(a["n"] for a in heard)
    assert len(provider.asked) == 4


class Behind:
    """A scripted editor behind the door. Its answers come back in an order drawn at random."""

    name = "openrouter"

    def __init__(self, seed, silent_once=None, model=None):
        self.model, self.dice = model or Model(), random.Random(seed)
        self.silent_once, self.steps, self.asked = silent_once, {}, 0

    async def think_json(self, *, system, user, **_):
        self.asked += 1
        step = self.steps[system, user]
        await asyncio.sleep(self.dice.random() / 500)
        if step.name == self.silent_once:
            self.silent_once = None
            raise failure(kind="parse", cost=0.01)
        payload = await self.model(step, system, user, "")
        return LLMCallResult(payload=payload, tokens_in=9, tokens_out=1, cost_usd=0.01)


def attempt(open_door, provider):
    door = open_door(provider)

    async def send(step, system, text, about):
        provider.steps[system, text] = step
        return await door.editor(step, system, text, about)

    told = asyncio.run(run.edit(run.Desk(M, send, {"sujet": "essai"}), stories=2))
    return [version.timeline for story in told for version in story.versions]


@pytest.mark.parametrize("silent_once", [None, "title", "check", "pick"])
def test_the_next_attempt_at_an_episode_asks_nobody_in_whatever_order_the_answers_came(
    open_door, ctx, silent_once
):
    """The whole editor, twice. One silence the first time: what was asked again is read too."""
    first, second, third = Behind(1, silent_once), Behind(2), Behind(3)
    attempt(open_door, first)
    paid, ctx.analysis_cost_usd = ctx.analysis_cost_usd, 0
    assert first.asked == pytest.approx(paid * 100) and paid > 0.3
    clips = attempt(open_door, second)
    known, ctx.analysis_cost_usd = ctx.analysis_cost_usd, 0
    assert second.asked == 0 and 0.3 < known <= paid
    assert attempt(open_door, third) == clips and third.asked == 0
    assert ctx.analysis_cost_usd == pytest.approx(known)


class Unpaid(Provider):
    """Refuses question 0 at once, and answers the others after a moment."""

    def __init__(self, moment=0.01):
        super().__init__()
        self.moment = moment

    async def think_json(self, **question):
        if question["user"] == "0":
            self.asked.append(question)
            raise failure(402)
        await asyncio.sleep(self.moment)
        return await super().think_json(**question)


async def six(door):
    """Six at once, each with a second question behind the first."""

    async def one(n):
        await door.editor(run.CUT, "the rules", str(n), "1a")
        return await door.editor(run.TITLE, "the rules", f"then {n}", "1a")

    return await together(*(one(n) for n in range(6)))


def test_what_is_on_its_way_is_let_in_before_the_attempt_stops(open_door):
    provider, back = Unpaid(), Provider()
    with pytest.raises(Away) as stopped:
        asyncio.run(six(open_door(provider)))
    assert account_refused(stopped.value), "whoever says it, it is the refusal that stopped us"
    assert sorted(q["user"] for q in provider.asked) == ["0", "1", "2", "3", "4", "5"]
    asyncio.run(six(open_door(back)))
    assert sorted(q["user"] for q in back.asked) == ["0", *(f"then {n}" for n in range(6))]


def test_an_answer_that_never_comes_does_not_hold_the_attempt(open_door, monkeypatch):
    monkeypatch.setattr(doors, "TIMEOUT", 0.05)
    with pytest.raises(Away):
        asyncio.run(asyncio.wait_for(six(open_door(Unpaid(moment=60))), 5))


def test_every_attempt_goes_further_than_the_one_before(open_door, tmp_path):
    """An account that pays for two questions at once, and an editor that sends eight."""

    class Poor(Behind):
        out = 0

        async def think_json(self, **question):
            if self.out == 2:
                raise failure(402)
            self.out += 1
            try:
                return await super().think_json(**question)
            finally:
                self.out -= 1

    bought, clips = 0, None
    while clips is None:
        provider = Poor(1)
        with suppress(Away):
            clips = attempt(open_door, provider)
        bought += provider.asked
        assert bought == len(list((tmp_path / "memory").glob("*.json"))), "an answer was lost"
    assert clips


def silent_about_every_clip(texts, clip):
    return None


@pytest.mark.parametrize("says", [silent_about_every_clip, silent_about_o2])
def test_what_the_second_reader_was_asked_again_is_counted_and_never_bought_twice(
    open_door, ctx, says
):
    """When it forgot every clip, the second question has the very words of the first."""
    first, second = Behind(1, model=Distracted(says)), Behind(2)
    clips = attempt(open_door, first)
    paid, ctx.analysis_cost_usd = ctx.analysis_cost_usd, 0
    assert len(first.model.shown) == 2 and paid == pytest.approx(first.asked / 100)
    calls = ctx.model_trace["stages"]["editor"]["calls"]
    assert [call["step"] for call in calls].count("pick") == 2
    assert attempt(open_door, second) == clips and second.asked == 0
    assert ctx.analysis_cost_usd == pytest.approx(paid)


def test_after_an_outage_between_the_two_readings_only_the_second_is_bought(open_door):
    class Gone(Distracted):
        def pick(self, text):
            if self.shown:
                raise failure(402)
            return super().pick(text)

    with pytest.raises(Away):
        attempt(open_door, Behind(1, model=Gone(silent_about_every_clip)))
    back = Behind(2)
    clips = attempt(open_door, back)
    assert all(timeline["bands"] for timeline in clips)
    assert [step for step, _ in back.model.asked] == ["pick", *["dress"] * len(clips)]
