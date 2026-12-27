"""A question of a few words tells an outage from a video that nobody can answer."""

import asyncio
import json
import time
from types import SimpleNamespace

import httpx
import pytest

from app import provider_probe
from app.pipeline import transcribe
from app.provider_probe import provider_answers
from app.providers import openrouter
from app.settings import Settings

pytestmark = pytest.mark.asyncio

YES = httpx.Response(200, json={"choices": [{"message": {"content": "Yes."}}]})
NOTHING_SAID = httpx.Response(200, json={"text": "", "words": [], "segments": []})
KEY_SPENT = {"error": {"code": 403, "metadata": {"limit_source": "openrouter_key_limit"}}}
NO_ROOM = {"error": {"code": 402, "metadata": {"limit_source": "openrouter_in_flight_budget"}}}
TOO_DEAR = {"error": {"code": 402, "metadata": {"limit_source": "openrouter_credits"}}}


@pytest.fixture
def provider(monkeypatch):
    """Answers every model and every sound, unless `words` or `sound` say otherwise."""
    bench = SimpleNamespace(words=YES, sound=NOTHING_SAID, models=[], sounds=[], affords=32_000)

    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/audio/transcriptions"):
            bench.sounds.append(request.content)
            reply = bench.sound
        else:
            question = json.loads(request.content)
            bench.models.append(question["model"])
            assert question["messages"][0]["content"] == "Answer with the word yes."
            assert "temperature" not in question
            dear = question["max_tokens"] > bench.affords
            reply = httpx.Response(402, json=TOO_DEAR) if dear else bench.words
        if isinstance(reply, float):
            await asyncio.sleep(reply)
            reply = YES
        if isinstance(reply, Exception):
            raise reply
        return httpx.Response(reply.status_code, content=reply.content)

    client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx, "AsyncClient",
        lambda **given: client(**{**given, "transport": httpx.MockTransport(handler)}),
    )

    def set_up(**values):
        settings = SimpleNamespace(**{
            "openrouter_api_key": "test-key", "openrouter_base_url": "https://provider.test/v1",
            "openrouter_http_referer": "", "openrouter_app_name": "", "ffmpeg_bin": "ffmpeg",
            "openrouter_transcribe_model": "ears", "asr_backend": "openrouter",
            "asr_fallback_to_openai": False, "has_full_fallback": False,
            "needed_models": frozenset({"writer", "opener"}), "selection_method": "v4", **values,
        })
        for module in (provider_probe, openrouter, transcribe):
            monkeypatch.setattr(module, "get_settings", lambda: settings)

    set_up()
    bench.set_up = set_up
    return bench


async def test_every_service_a_video_needs_is_asked_once(provider):
    assert await provider_answers()
    assert sorted(provider.models) == ["opener", "writer"]
    (sound,) = provider.sounds
    assert len(sound) < 20_000  # one second, compressed
    # Whoever may transcribe a video may answer: the first one busy is not an outage.
    assert b'{"only": ["deepinfra", "together"], "allow_fallbacks": true}' in sound


@pytest.mark.parametrize("asked", ["words", "sound"])
@pytest.mark.parametrize(
    ("reply", "answers"),
    [
        (httpx.Response(401), False),
        (httpx.Response(402), False),
        # These few words offend nobody: when they are refused, it is our account.
        (httpx.Response(403), False),
        (httpx.Response(403, json=KEY_SPENT), False),
        (httpx.Response(429), False),
        (httpx.Response(503), False),
        (httpx.ConnectError("no route"), False),
        (httpx.ReadTimeout("slow"), False),
        # A question it does not like, or one too many, is still somebody who answers.
        (httpx.Response(400), True),
        (httpx.Response(402, json=NO_ROOM), True),
        (httpx.Response(200, json={}), True),
    ],
)
async def test_only_a_refusal_or_a_silence_is_an_outage(provider, asked, reply, answers):
    setattr(provider, asked, reply)
    assert await provider_answers() is answers
    # Asked once: the patience a video deserves would last longer than this question may.
    assert len(provider.sounds) == 1 and len(provider.models) == 2


async def test_a_balance_too_low_for_a_clip_is_found_out_before_a_video_leaves(provider):
    """A few words would still pass. The video would be fetched, and stop at its first opening."""
    provider.affords = 31_999
    assert not await provider_answers()
    provider.set_up(selection_method="legacy")  # its questions are ten times cheaper
    assert await provider_answers()


async def test_an_outage_told_inside_a_fine_answer_is_one(provider):
    provider.words = httpx.Response(200, json={"error": {"code": 502, "message": "upstream"}})
    assert not await provider_answers()


async def test_a_silent_provider_never_holds_us_long(provider, monkeypatch):
    monkeypatch.setattr(provider_probe, "ANSWER_SECONDS", 0.2)
    provider.words = 30.0
    began = time.monotonic()
    assert not await provider_answers()
    assert time.monotonic() - began < 2


async def test_those_who_ask_together_share_one_question(provider):
    assert await asyncio.gather(*(provider_answers() for _ in range(6))) == [True] * 6
    assert len(provider.models) == 2 and len(provider.sounds) == 1
    assert await provider_answers()  # the next one is a new question
    assert len(provider.models) == 4


async def test_one_who_leaves_does_not_take_the_answer_from_the_others(provider):
    provider.words = 0.2
    leaves, stays = [asyncio.create_task(provider_answers()) for _ in range(2)]
    await asyncio.sleep(0.05)
    leaves.cancel()
    assert await stays
    with pytest.raises(asyncio.CancelledError):
        await leaves


async def test_what_is_made_elsewhere_is_not_asked(provider):
    provider.sound = httpx.Response(503)
    provider.set_up(asr_backend="mlx_whisper")  # this machine transcribes
    assert await provider_answers()
    provider.set_up(has_full_fallback=True)  # another provider makes the videos meanwhile
    provider.words = httpx.Response(503)
    assert await provider_answers()
    assert not provider.sounds


async def test_a_breakdown_of_ours_never_accuses_the_provider(provider):
    provider.set_up(ffmpeg_bin="/nowhere/ffmpeg")
    assert await provider_answers()


async def test_the_editor_needs_its_three_models():
    chosen = {"campaign_model": "a", "editor_model": "b", "editor_opening_model": "c"}
    fake = SimpleNamespace(**chosen, primary_text_model="d", selection_method="v4")
    assert Settings.needed_models.fget(fake) == {"a", "b", "c"}
    fake.selection_method = "legacy"
    assert Settings.needed_models.fget(fake) == {"d"}
