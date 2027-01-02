import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

from app.pipeline.failures import account_refused
from app.providers import openrouter
from app.providers.base import ProviderError
from app.providers.openrouter import OpenRouterProvider


def response(text='{"ok":true}', tokens=10):
    return {
        "choices": [{"message": {"content": text}}],
        "usage": {"prompt_tokens": tokens, "completion_tokens": tokens},
    }


def client(monkeypatch, replies):
    requests = []

    async def handler(request):
        requests.append(json.loads(request.content))
        return replies[len(requests) - 1]

    provider = OpenRouterProvider()
    monkeypatch.setattr(
        provider,
        "_client",
        lambda: httpx.AsyncClient(
            transport=httpx.MockTransport(handler), base_url="https://example.com"
        ),
    )
    sleeper = AsyncMock()
    monkeypatch.setattr(openrouter.asyncio, "sleep", sleeper)
    return provider, requests, sleeper


async def call(provider):
    return await provider.chat_json(
        model="test", system="Return JSON.", user="Test", max_tokens=2048
    )


@pytest.mark.parametrize("status", [400, 401, 402, 403, 404, 422])
async def test_permanent_http_failures_do_not_spend_five_retries(monkeypatch, status):
    provider, requests, sleeper = client(
        monkeypatch, [httpx.Response(status, text="request rejected")]
    )
    with pytest.raises(ProviderError) as error:
        await call(provider)
    assert error.value.status_code == status
    assert len(requests) == 1
    sleeper.assert_not_awaited()


@pytest.mark.parametrize("refusal", [
    httpx.Response(400, text="reasoning is mandatory and cannot be disabled"),
    httpx.Response(400, json={"error": {
        "code": 400, "message": "Provider returned error",
        "metadata": {"raw": "Budget 0 is invalid for thinking_budget"},
    }}),
])
async def test_reasoning_recovery_keeps_original_budget(monkeypatch, refusal):
    provider, requests, _ = client(
        monkeypatch,
        [
            refusal,
            httpx.Response(200, json=response()),
        ],
    )
    assert (await call(provider)).payload == {"ok": True}
    assert requests[0]["reasoning"] == {"max_tokens": 0}
    assert "reasoning" not in requests[1]
    assert [request["max_tokens"] for request in requests] == [2048, 2048]


async def test_usage_includes_discarded_non_json_response(monkeypatch):
    provider, requests, _ = client(
        monkeypatch,
        [
            httpx.Response(200, json=response("invalid output", 20)),
            httpx.Response(200, json=response(tokens=10)),
        ],
    )
    result = await call(provider)
    assert result.tokens_total == 60
    assert len(requests) == 2


@pytest.mark.parametrize("actual", ["resolved-version", None])
async def test_model_metadata_uses_response_when_available(monkeypatch, actual):
    data = response()
    if actual:
        data["model"] = actual
    provider, _, _ = client(monkeypatch, [httpx.Response(200, json=data)])
    result = await call(provider)
    assert result.model == (actual or "test")
    assert result.model_source == ("response" if actual else "request")


async def test_rate_limit_retries_with_bounded_retry_after(monkeypatch):
    provider, requests, sleeper = client(
        monkeypatch,
        [
            httpx.Response(429, text="rate limit", headers={"retry-after": "3600"}),
            httpx.Response(200, json=response()),
        ],
    )
    await call(provider)
    sleeper.assert_awaited_once_with(10)
    assert len(requests) == 2


async def test_retries_and_failed_usage_are_bounded(monkeypatch):
    provider, requests, sleeper = client(
        monkeypatch, [httpx.Response(200, json=response("not json")) for _ in range(3)]
    )
    with pytest.raises(ProviderError) as error:
        await call(provider)
    assert len(requests) == 3
    assert sleeper.await_count == 2
    assert error.value.tokens_in + error.value.tokens_out == 60


async def call_model(provider, model, max_tokens=512):
    return await provider.chat_json(
        model=model, system="Return JSON.", user="Test", max_tokens=max_tokens
    )


async def test_locked_reasoning_model_gets_output_floor(monkeypatch):
    provider, requests, _ = client(monkeypatch, [httpx.Response(200, json=response())])
    await call_model(provider, "google/gemini-3.8-flash", max_tokens=512)
    assert requests[0]["max_tokens"] >= 6000
    assert requests[0]["reasoning"] == {"max_tokens": 0}


async def test_reasoning_refusal_keeps_the_output_floor(monkeypatch):
    provider, requests, _ = client(
        monkeypatch,
        [
            httpx.Response(400, text="Reasoning is mandatory for this endpoint"),
            httpx.Response(200, json=response()),
        ],
    )
    await call_model(provider, "google/gemini-3.8-flash", max_tokens=512)
    assert "reasoning" not in requests[1]
    assert requests[1]["max_tokens"] >= 6000


async def test_truncated_json_is_detected_and_retried_with_a_larger_budget(monkeypatch):
    truncated = {
        "choices": [{"message": {"content": '{"arcs": [{"sta'}, "finish_reason": "length"}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 2048},
    }
    provider, requests, _ = client(
        monkeypatch,
        [httpx.Response(200, json=truncated), httpx.Response(200, json=response())],
    )
    result = await call(provider)
    assert result.payload == {"ok": True}
    assert [r["max_tokens"] for r in requests] == [2048, 4096]


async def test_a_model_that_thinks_in_circles_is_asked_again_one_level_lower(monkeypatch):
    lost = {
        "choices": [{"message": {"content": ""}, "finish_reason": "length"}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 2048},
    }
    provider, requests, _ = client(monkeypatch, [
        httpx.Response(200, json=lost), httpx.Response(200, json=lost),
        httpx.Response(200, json=response()),
    ])
    result = await provider.chat_json(
        model="test", system="Return JSON.", user="Test", max_tokens=2048,
        reasoning_effort="medium",
    )
    assert result.payload == {"ok": True}
    # Never more budget for the same thinking; more room only once it is at its lowest.
    assert [(r["reasoning"]["effort"], r["max_tokens"]) for r in requests] == [
        ("medium", 2048), ("low", 2048), ("low", 4096)
    ]


async def test_truncation_never_parses_a_complete_looking_fragment(monkeypatch):
    # A cut answer can still be valid JSON (e.g. an early-closed object): the
    # finish_reason, not the parser, decides.
    cut = {
        "choices": [{"message": {"content": '{"ok": true}'}, "finish_reason": "length"}],
        "usage": {},
    }
    provider, requests, _ = client(monkeypatch, [httpx.Response(200, json=cut)] * 3)
    with pytest.raises(ProviderError) as error:
        await call(provider)
    assert error.value.kind == "truncated"
    assert len(requests) == 3


async def test_a_caller_can_set_the_thinking_level_of_a_reasoning_model(monkeypatch):
    import httpx as _httpx

    from app.providers.openrouter import OpenRouterProvider as Provider

    bodies = []

    async def handler(request):
        bodies.append(json.loads(request.content))
        return _httpx.Response(200, json={
            "choices": [{"message": {"content": "{\"ok\": true}"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 5, "completion_tokens": 5},
        })

    provider = Provider()
    monkeypatch.setattr(provider, "_client", lambda: _httpx.AsyncClient(
        transport=_httpx.MockTransport(handler), base_url="https://example.com"))
    await provider.chat_json(model="google/gemini-3.8-flash", system="s", user="u",
                             max_tokens=12_000, reasoning_effort="medium")
    await provider.chat_json(model="google/gemini-3.8-flash", system="s", user="u")
    assert bodies[0]["reasoning"] == {"effort": "medium"}
    assert bodies[1]["reasoning"] == {"max_tokens": 0}  # the lock's profile, unchanged


# --- a model that thinks first -------------------------------------------------


async def think(provider, **more):
    asked = {"effort": "high", "max_tokens": 32_000, **more}
    return await provider.think_json(model="claude", system="Tu montes.", user="Texte.", **asked)


async def test_a_thinking_model_is_given_an_effort_and_its_instructions_are_cached(monkeypatch):
    provider, requests, _ = client(monkeypatch, [httpx.Response(200, json=response())])
    assert (await think(provider)).payload == {"ok": True}
    [body] = requests
    assert body["reasoning"] == {"effort": "high"} and body["max_tokens"] == 32_000
    # The provider refuses a request that carries what the model does not know.
    assert not {"temperature", "response_format", "tools"} & body.keys()
    [instructions] = body["messages"][0]["content"]
    assert instructions["cache_control"] == {"type": "ephemeral"}
    assert body["messages"][1] == {"role": "user", "content": "Texte."}


async def test_a_web_search_brings_back_the_pages_it_read_once_each(monkeypatch):
    answer = response()
    answer["choices"][0]["message"]["annotations"] = [
        {"type": "url_citation", "url_citation": {"url": url}}
        for url in ("https://a.example/1", "https://b.example/2", "https://a.example/1")
    ] + [{"type": "file"}]
    provider, requests, _ = client(monkeypatch, [httpx.Response(200, json=answer)])
    result = await think(provider, searches=6)
    assert result.links == ("https://a.example/1", "https://b.example/2")
    assert requests[0]["tools"] == [
        {"type": "openrouter:web_search", "parameters": {"max_uses": 6}}
    ]


async def test_what_was_billed_counts_every_try(monkeypatch):
    replies = [response("pas du JSON"), response()]
    for reply, cost in zip(replies, (0.02, 0.03), strict=True):
        reply["usage"]["cost"] = cost
    provider, _, _ = client(monkeypatch, [httpx.Response(200, json=r) for r in replies])
    assert (await think(provider)).cost_usd == pytest.approx(0.05)


async def test_a_failure_says_what_it_cost(monkeypatch):
    replies = [response("pas du JSON") for _ in range(3)]
    for reply in replies:
        reply["usage"]["cost"] = 0.02
    provider, _, _ = client(monkeypatch, [httpx.Response(200, json=r) for r in replies])
    with pytest.raises(ProviderError) as error:
        await think(provider)
    assert error.value.cost_usd == pytest.approx(0.06) and error.value.tokens_out == 30


CAPPED = {"message": "Key limit exceeded", "metadata": {"limit_source": "openrouter_key_limit"}}


MODERATED = {
    "error": {"code": 403, "message": "Your input was flagged",
              "metadata": {"flagged_input": "Une phrase du client", "reasons": ["violence"]}},
    "user_id": "user_2x",
}


@pytest.mark.parametrize("reply", [
    httpx.Response(403, json={"error": {"code": 403, **CAPPED}}),
    httpx.Response(200, json={"error": {"code": 403, **CAPPED}}),
])
async def test_the_cap_of_our_own_key_is_our_account_and_not_the_video(monkeypatch, reply):
    provider, requests, _ = client(monkeypatch, [reply])
    with pytest.raises(ProviderError) as error:
        await think(provider)
    assert account_refused(error.value) and len(requests) == 1


async def test_a_forbidden_request_stays_forbidden(monkeypatch):
    provider, _, _ = client(monkeypatch, [httpx.Response(403, json={"error": {"code": 403}})])
    with pytest.raises(ProviderError) as error:
        await think(provider)
    assert error.value.status_code == 403 and not account_refused(error.value)


@pytest.mark.parametrize("reply", [
    httpx.Response(403, json=MODERATED),
    httpx.Response(200, json=MODERATED),
    httpx.Response(502, text="<html>Une phrase du client</html>"),
])
async def test_a_refusal_never_repeats_the_words_of_the_customer(monkeypatch, reply):
    """It goes to a log, and OpenRouter quotes what it was sent beside the reason it gives."""
    provider, _, _ = client(monkeypatch, [reply] * 5)
    with pytest.raises(ProviderError) as error:
        await call(provider)
    assert "phrase du client" not in str(error.value) and "user_2x" not in str(error.value)
    assert "flagged" in str(error.value) or "openrouter 502" in str(error.value)


def refused(limit_source):
    return {"error": {"code": 402, "message": "This request would exceed your available credits",
                      "metadata": {"limit_source": limit_source}}}


NO_ROOM = refused("openrouter_in_flight_budget")


@pytest.mark.parametrize("refusal", [
    httpx.Response(402, json=NO_ROOM, headers={"retry-after": "70"}),
    httpx.Response(200, json=NO_ROOM),
])
async def test_a_question_that_does_not_fit_beside_the_others_waits_for_them(monkeypatch, refusal):
    """Seven refusals: more than any question gets as tries, and none of them costs one."""
    provider, requests, sleeper = client(
        monkeypatch, [refusal] * 7 + [httpx.Response(200, json=response())]
    )
    assert (await think(provider)).payload == {"ok": True}
    assert len(requests) == 8 and requests[0] == requests[-1]
    soon = openrouter.ROOM_AGAIN_SECONDS
    assert all(soon <= waited.args[0] <= 1.5 * soon for waited in sleeper.await_args_list)


async def test_it_looks_again_long_before_the_two_minutes_openrouter_names(monkeypatch):
    """Whenever the room comes back, little time is lost; and one that never comes is not asked
    for every five seconds."""
    refusal = httpx.Response(402, json=NO_ROOM, headers={"retry-after": "120"})
    provider, requests, sleeper = client(monkeypatch, [refusal] * 40)
    clock = SimpleNamespace(now=0.0, monotonic=lambda: clock.now)
    looked = []

    def later(seconds):
        looked.append((clock.now, seconds))
        clock.now += seconds

    monkeypatch.setattr(openrouter, "time", clock)
    sleeper.side_effect = later
    with pytest.raises(ProviderError):
        await think(provider)
    assert all(wait <= 1.5 * max(5.0, waited / 4) for waited, wait in looked)
    assert max(wait for _, wait in looked) <= 1.5 * 120
    assert clock.now <= openrouter.ROOM_SECONDS and len(requests) <= 25


async def test_a_question_dearer_than_all_we_have_does_not_wait(monkeypatch):
    provider, requests, sleeper = client(
        monkeypatch, [httpx.Response(402, json=refused("openrouter_credits"))]
    )
    with pytest.raises(ProviderError) as error:
        await think(provider)
    assert account_refused(error.value) and len(requests) == 1
    sleeper.assert_not_awaited()


async def test_room_that_never_comes_is_our_account_and_not_the_video(monkeypatch):
    monkeypatch.setattr(openrouter, "ROOM_SECONDS", 0.0)
    provider, requests, _ = client(monkeypatch, [httpx.Response(402, json=NO_ROOM)])
    with pytest.raises(ProviderError) as error:
        await think(provider)
    assert account_refused(error.value) and len(requests) == 1
