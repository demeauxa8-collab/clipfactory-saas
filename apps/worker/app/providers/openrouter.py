from __future__ import annotations

import asyncio
import base64
import math
import random
import time
from collections.abc import Awaitable, Callable
from contextlib import suppress
from typing import Any, TypeVar

import httpx
import structlog

from ..models_lock import model_profile
from ..settings import get_settings
from ._jsonparse import extract_json
from .base import ImageInput, LLMCallResult, LLMProvider, ProviderError

log = structlog.get_logger()

T = TypeVar("T")

# Ceiling for the automatic budget increase after a truncated answer.
MAX_OUTPUT_TOKENS = 32_000
# After an answer lost to endless thinking: one level lower, same budget.
CALMER_EFFORT = {"xhigh": "high", "high": "medium", "medium": "low"}
# Spending caps of our own: OpenRouter answers 403, as it does for a forbidden request.
OUR_CAPS = frozenset({
    "openrouter_key_limit", "openrouter_workspace_budget", "openrouter_guardrail_budget",
})
# With a low balance, OpenRouter holds the highest price of each question until it is paid for, and
# refuses the next one when it does not fit beside them. That is a 402 as well, but it passes.
IN_FLIGHT = "openrouter_in_flight_budget"
ROOM_AGAIN_SECONDS = 5.0  # before the first new try
ROOM_SECONDS = 900.0  # no room for that long: the balance is too low to work


class NoRoom(ProviderError):
    """Refused because of our other questions, not because of this one."""


class MustThink(ProviderError):
    """The model does not answer a question that forbids it to think."""


# How that is said, by OpenRouter or by the provider behind it, whose answer comes in its metadata.
_MUST_THINK = ("reasoning is mandatory", "cannot be disabled", "thinking_budget", "thinking budget")


def refusal(message: str, error: Any, status: Any, retry_after: str | None) -> ProviderError:
    """What OpenRouter means. 402 when it is our account that cannot pay, whatever the status."""
    metadata = error.get("metadata") if isinstance(error, dict) else None
    limit = metadata.get("limit_source") if isinstance(metadata, dict) else None
    try:
        wait = float(retry_after or 0)
    except ValueError:
        wait = math.nan
    if limit == IN_FLIGHT:
        wait = wait if wait > 0 else None
        return NoRoom(message, kind="http", status_code=402, retry_after=wait)
    said = str(error).lower()
    thinks = status in {400, 422} and any(words in said for words in _MUST_THINK)
    return (MustThink if thinks else ProviderError)(
        message,
        kind="http",
        status_code=402 if limit in OUR_CAPS else status,
        retry_after=min(10, max(0, wait)) if math.isfinite(wait) else None,
    )


def own_words(error: Any) -> str:
    """Why OpenRouter refuses, as it says it. The rest of its answer may repeat what we sent, the
    words of a customer's video, and names our account: neither belongs in a log."""
    message = error.get("message") if isinstance(error, dict) else None
    return str(message or "no reason given")[:300]


async def when_there_is_room(ask: Callable[[], Awaitable[T]]) -> T:
    """Ask, and ask again for as long as only our other questions stand in the way.

    OpenRouter names the longest wait: two minutes, whatever is in the way (seen on real videos,
    where these waits added up to a third of the time). The room comes back as soon as one of those
    questions is answered, so this one looks again after a quarter of the time it has waited.
    """
    began = time.monotonic()
    while True:
        try:
            return await ask()
        except NoRoom as exc:
            waited = time.monotonic() - began
            again = max(ROOM_AGAIN_SECONDS, waited / 4)
            # Those refused together do not come back together.
            wait = min(again, exc.retry_after or again) * random.uniform(1, 1.5)
            if waited + wait > ROOM_SECONDS:
                raise
            log.info("openrouter.no_room", waited=round(waited, 1), wait=round(wait, 1))
            await asyncio.sleep(wait)


def _apply_model_profile(body: dict[str, Any], model: str) -> dict[str, Any]:
    """Output floor and reasoning budget from models.lock.toml, per model.

    A reasoning model needs headroom: its thinking tokens count against
    max_tokens, and a too-small budget truncates the JSON. Reasoning is sent
    disabled (or capped) when the lock says so; a model that refuses gets the
    field removed by the retry loop while keeping this floor.
    """
    profile = model_profile(model)
    body["max_tokens"] = max(int(body["max_tokens"]), profile.min_output_tokens)
    if profile.reasoning_max_tokens is None:
        body.pop("reasoning", None)
    else:
        body["reasoning"] = {"max_tokens": profile.reasoning_max_tokens}
    return body


class OpenRouterProvider(LLMProvider):
    """OpenAI-compatible HTTP client for OpenRouter.

    Serves the text, vision-deep, vision-cheap and clip-judge stages; which
    model each stage uses comes from models.lock.toml via settings.
    """

    name = "openrouter"

    def __init__(self, timeout_seconds: float = 90.0) -> None:
        self._timeout = timeout_seconds

    # ----- internal -----

    def _client(self) -> httpx.AsyncClient:
        s = get_settings()
        if not s.openrouter_api_key:
            raise ProviderError("OPENROUTER_API_KEY not set", kind="http")
        return httpx.AsyncClient(
            base_url=s.openrouter_base_url,
            timeout=self._timeout,
            headers={
                "Authorization": f"Bearer {s.openrouter_api_key}",
                "HTTP-Referer": s.openrouter_http_referer,
                "X-Title": s.openrouter_app_name,
                "Content-Type": "application/json",
            },
        )

    async def _post_chat(self, body: dict[str, Any]) -> dict[str, Any]:
        try:
            async with self._client() as client:
                resp = await client.post("/chat/completions", json=body)
        except httpx.TimeoutException as exc:
            raise ProviderError(f"timeout: {exc}", kind="timeout") from exc
        except httpx.HTTPError as exc:
            raise ProviderError(f"http error: {exc}", kind="http") from exc

        if resp.status_code >= 400:
            try:
                error = resp.json()["error"]
            except (ValueError, KeyError, TypeError):
                error = resp.text
            raise refusal(
                f"openrouter {resp.status_code}: {own_words(error)}",
                error,
                resp.status_code,
                resp.headers.get("retry-after"),
            )

        try:
            data = resp.json()
            if not isinstance(data, dict):
                raise ValueError("expected a JSON object")
            if isinstance(data.get("error"), dict):
                error = data["error"]
                raise refusal(
                    own_words(error), error, error.get("code"), resp.headers.get("retry-after")
                )
            return data
        except ValueError as exc:
            raise ProviderError(f"non-json response: {exc}", kind="parse") from exc

    async def ping(self, model: str, max_tokens: int = 16) -> None:
        """A few words, to know whether anybody answers. It raises like any other question, but for
        lack of room: whoever says so is there."""
        with suppress(NoRoom):
            await self._post_chat({
                "model": model,
                "max_tokens": max_tokens,
                "messages": [{"role": "user", "content": "Answer with the word yes."}],
            })

    @staticmethod
    def _extract_text(data: dict[str, Any]) -> str:
        choices = data.get("choices") or []
        if not choices:
            raise ProviderError("no choices in response", kind="empty")
        if choices[0].get("finish_reason") == "length":
            # Output budget exhausted (often by reasoning tokens): the JSON is
            # cut. Retry with a larger budget instead of parsing a fragment.
            raise ProviderError("response truncated (finish_reason=length)", kind="truncated")
        msg = choices[0].get("message") or {}
        content = msg.get("content")
        if isinstance(content, list):
            # OpenRouter sometimes returns a content array (vision style).
            parts = [c.get("text", "") for c in content if isinstance(c, dict)]
            return "".join(parts)
        return str(content or "")

    @staticmethod
    def _extract_usage(data: dict[str, Any]) -> tuple[int, int]:
        usage = data.get("usage") or {}
        return int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0)

    @staticmethod
    def _extract_cost(data: dict[str, Any]) -> float:
        return float((data.get("usage") or {}).get("cost") or 0)

    @staticmethod
    def _extract_links(data: dict[str, Any]) -> tuple[str, ...]:
        notes = data["choices"][0]["message"].get("annotations") or []
        found = [(note.get("url_citation") or {}).get("url") for note in notes]
        return tuple(dict.fromkeys(url for url in found if url))

    async def _post_and_extract(
        self, body: dict[str, Any], model: str, label: str, attempts: int = 3
    ) -> LLMCallResult:
        """POST then JSON-parse, retrying when the model returns non-JSON.

        Some OpenRouter models intermittently ignore ``response_format`` and
        answer with prose/empty content; a fresh sample almost always parses.
        """
        if attempts < 1:
            raise ValueError("attempts must be positive")
        body = dict(body)
        last_exc: Exception | None = None
        total_in = total_out = 0
        cost = 0.0
        for attempt in range(attempts):
            try:
                data = await when_there_is_room(lambda: self._post_chat(body))
                tin, tout = self._extract_usage(data)
                total_in += tin
                total_out += tout
                cost += self._extract_cost(data)
                text = self._extract_text(data)
                payload = extract_json(text)
                return LLMCallResult(
                    payload=payload, tokens_in=total_in, tokens_out=total_out,
                    model=data.get("model") or model,
                    model_source="response" if data.get("model") else "request",
                    cost_usd=cost, links=self._extract_links(data),
                )
            except (ProviderError, ValueError) as exc:
                last_exc = exc
                if isinstance(exc, MustThink) and "reasoning" in body:
                    # Asked again as the model likes it, with the output budget of the caller.
                    body.pop("reasoning")
                    log.info("openrouter.reasoning_required", model=model)
                elif isinstance(exc, ProviderError) and exc.kind == "truncated":
                    effort = (body.get("reasoning") or {}).get("effort")
                    if effort in CALMER_EFFORT:
                        # The model thought in circles (measured: 15.4k thinking
                        # tokens out of 16k). A larger budget buys more of the
                        # same; one level lower answers.
                        body["reasoning"] = {"effort": CALMER_EFFORT[effort]}
                    else:
                        body["max_tokens"] = min(
                            MAX_OUTPUT_TOKENS, max(int(body.get("max_tokens") or 0) * 2, 1024)
                        )
                    log.info(
                        "openrouter.truncated_retry", model=model,
                        max_tokens=body["max_tokens"], reasoning=body.get("reasoning"),
                    )
                elif isinstance(exc, ProviderError) and exc.status_code is not None:
                    if exc.status_code not in {408, 409, 429} and not (
                        isinstance(exc.status_code, int) and 500 <= exc.status_code <= 599
                    ):
                        break
                if attempt + 1 < attempts:
                    delay = min(2, 0.25 * 2**attempt)
                    if isinstance(exc, ProviderError) and exc.retry_after is not None:
                        delay = max(delay, min(10, max(0, exc.retry_after)))
                    await asyncio.sleep(delay)
        if isinstance(last_exc, ProviderError):
            failed = last_exc
        else:
            failed = ProviderError(
                f"{label} failed after {attempts} tries: {last_exc}", kind="parse"
            )
        failed.tokens_in, failed.tokens_out, failed.cost_usd = total_in, total_out, cost
        raise failed

    # ----- public API -----

    async def chat_json(
        self,
        *,
        model: str,
        system: str,
        user: str,
        max_tokens: int = 4096,
        temperature: float = 0.2,
        reasoning_effort: str | None = None,
    ) -> LLMCallResult:
        body: dict[str, Any] = {
            "model": model,
            "max_tokens": max_tokens,
            "temperature": temperature,
            # Disable model "thinking": reasoning tokens otherwise eat the
            # max_tokens budget and truncate the JSON (e.g. Gemini 2.5 Flash).
            "reasoning": {"max_tokens": 0},
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        body = _apply_model_profile(body, model)
        if reasoning_effort is not None:
            # A caller-owned thinking level. Gemini 3 refuses reasoning=0
            # ("reasoning is mandatory") and a token budget gives no control:
            # OpenRouter passes it as thinkingBudget, which Google maps to a
            # level (documented; measured: under a 6,144-token budget an
            # editorial selection thought 11.5k, then 23k tokens). The effort
            # maps directly to thinkingLevel.
            body["reasoning"] = {"effort": reasoning_effort}
        return await self._post_and_extract(body, model, "parse")

    async def think_json(
        self,
        *,
        model: str,
        system: str,
        user: str,
        effort: str,
        max_tokens: int,
        searches: int = 0,
    ) -> LLMCallResult:
        """A question to a model that thinks first (Claude). ``max_tokens`` holds its thinking and
        its answer. ``searches``: how many times it may search the web, 0 for never.

        No temperature and no ``response_format``: these models set the first themselves, and
        the second is not documented next to a web search. The instructions come first and never
        change from one video to the next, so they are read from the cache.
        """
        body: dict[str, Any] = {
            "model": model,
            "max_tokens": max_tokens,
            "reasoning": {"effort": effort},
            "messages": [
                {
                    "role": "system",
                    "content": [
                        {"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}
                    ],
                },
                {"role": "user", "content": user},
            ],
        }
        if searches:
            body["tools"] = [
                {"type": "openrouter:web_search", "parameters": {"max_uses": searches}}
            ]
        return await self._post_and_extract(body, model, "answer")

    async def vision_json(
        self,
        *,
        model: str,
        system: str,
        user_text: str,
        images: list[ImageInput],
        max_tokens: int = 2048,
        temperature: float = 0.2,
    ) -> LLMCallResult:
        # Build OpenAI-style content array with image_url entries.
        content: list[dict[str, Any]] = []
        for img in images:
            if img.url:
                content.append({"type": "image_url", "image_url": {"url": img.url}})
            elif img.bytes_jpeg:
                b64 = base64.b64encode(img.bytes_jpeg).decode("ascii")
                content.append(
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:image/jpeg;base64,{b64}"},
                    }
                )
        content.append({"type": "text", "text": user_text})

        body: dict[str, Any] = {
            "model": model,
            "max_tokens": max_tokens,
            "temperature": temperature,
            # Disable "thinking" here too: on vision calls Gemini's reasoning
            # tokens otherwise consume the whole max_tokens budget and truncate
            # the JSON to a few characters.
            "reasoning": {"max_tokens": 0},
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": content},
            ],
        }
        return await self._post_and_extract(
            _apply_model_profile(body, model), model, "vision parse"
        )

    async def video_json(
        self,
        *,
        model: str,
        system: str,
        user_text: str,
        video_mp4: bytes,
        max_tokens: int = 1024,
        temperature: float = 0.0,
    ) -> LLMCallResult:
        """Native video input (e.g. Gemini) as an inline mp4 data URL."""
        b64 = base64.b64encode(video_mp4).decode("ascii")
        body: dict[str, Any] = {
            "model": model,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "reasoning": {"max_tokens": 0},
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system},
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "video_url",
                            "video_url": {"url": f"data:video/mp4;base64,{b64}"},
                        },
                        {"type": "text", "text": user_text},
                    ],
                },
            ],
        }
        return await self._post_and_extract(
            _apply_model_profile(body, model), model, "video parse"
        )
