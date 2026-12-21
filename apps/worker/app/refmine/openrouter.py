"""Minimal OpenRouter chat client for research calls, with ledger accounting.

The API key is read from a dotenv-style file chosen by the operator at run time.
It is kept in memory only and never logged, echoed or written anywhere.
"""

from __future__ import annotations

import base64
import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from .budget import CostLedger, LedgerEntry

API_URL = "https://openrouter.ai/api/v1/chat/completions"
# YouTube links are accepted only by Gemini served from Google AI Studio.
YOUTUBE_PROVIDER = "google-ai-studio"


class OpenRouterError(RuntimeError):
    """The provider refused or returned an unusable answer."""


def load_api_key(env_file: Path, name: str = "OPENROUTER_API_KEY") -> str:
    """Return the value of ``name`` from a dotenv file without exposing it."""
    for raw in env_file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line.startswith("export "):
            line = line[7:].lstrip()
        if not line.startswith(name + "="):
            continue
        value = line.split("=", 1)[1].strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        if not value:
            break
        return value
    raise OpenRouterError(f"missing_key:{name}")


def video_part(source: str | Path, *, max_bytes: int = 18_000_000) -> dict[str, Any]:
    """A ``video_url`` content part: YouTube URL as is, local MP4 as base64."""
    text = str(source)
    if text.startswith(("https://www.youtube.com/", "https://youtube.com/", "https://youtu.be/")):
        return {"type": "video_url", "video_url": {"url": text}}
    path = Path(source)
    data = path.read_bytes()
    if len(data) > max_bytes:
        raise OpenRouterError("local_video_too_large")
    encoded = base64.b64encode(data).decode("ascii")
    return {"type": "video_url", "video_url": {"url": f"data:video/mp4;base64,{encoded}"}}


@dataclass(frozen=True)
class ChatResult:
    content: str
    cost_usd: float
    prompt_tokens: int
    completion_tokens: int
    reasoning_tokens: int
    model: str
    seconds: float


class OpenRouterClient:
    def __init__(
        self,
        api_key: str,
        ledger: CostLedger,
        *,
        timeout_s: float = 240,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not api_key:
            raise OpenRouterError("empty_key")
        self._headers = {"Authorization": f"Bearer {api_key}"}
        self._ledger = ledger
        self._client = httpx.Client(timeout=timeout_s, transport=transport)

    def close(self) -> None:
        self._client.close()

    def chat(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
        stage: str,
        item: str,
        reserve_usd: float,
        response_schema: dict[str, Any] | None = None,
        max_tokens: int = 4000,
        temperature: float = 0.2,
        provider_order: tuple[str, ...] = (),
        reasoning_effort: str | None = None,
        retries: int = 1,
    ) -> ChatResult:
        body: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "usage": {"include": True},
        }
        if response_schema is not None:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "result", "strict": True, "schema": response_schema},
            }
        if provider_order:
            body["provider"] = {"order": list(provider_order), "allow_fallbacks": False}
        if reasoning_effort:
            body["reasoning"] = {"effort": reasoning_effort}
        attempt = 0
        while True:
            self._ledger.check(reserve_usd)
            started = time.perf_counter()
            try:
                response = self._client.post(API_URL, headers=self._headers, json=body)
            except httpx.HTTPError as exc:
                if attempt < retries:
                    attempt += 1
                    time.sleep(3 * attempt)
                    continue
                raise OpenRouterError(f"transport:{type(exc).__name__}") from exc
            seconds = time.perf_counter() - started
            if response.status_code in (429, 500, 502, 503, 504) and attempt < retries:
                attempt += 1
                time.sleep(5 * attempt)
                continue
            try:
                payload = response.json()
            except json.JSONDecodeError as exc:
                raise OpenRouterError(f"http_{response.status_code}:not_json") from exc
            usage = payload.get("usage") or {}
            cost = float(usage.get("cost") or 0.0)
            details = usage.get("completion_tokens_details") or {}
            entry = LedgerEntry(
                stage=stage,
                model=model,
                item=item,
                cost_usd=cost,
                prompt_tokens=int(usage.get("prompt_tokens") or 0),
                completion_tokens=int(usage.get("completion_tokens") or 0),
                reasoning_tokens=int(details.get("reasoning_tokens") or 0),
                cost_source="provider" if "cost" in usage else "missing",
                ok=response.status_code == 200 and "choices" in payload,
            )
            # Failed calls are recorded too: a refusal can still be billed.
            self._ledger.record(entry)
            if response.status_code != 200 or "choices" not in payload:
                error = payload.get("error") or {}
                message = str(error.get("message", ""))[:300]
                raise OpenRouterError(f"http_{response.status_code}:{message}")
            choice = payload["choices"][0]
            content = (choice.get("message") or {}).get("content") or ""
            if choice.get("finish_reason") == "length":
                raise OpenRouterError("truncated_output")
            return ChatResult(
                content=content,
                cost_usd=cost,
                prompt_tokens=entry.prompt_tokens,
                completion_tokens=entry.completion_tokens,
                reasoning_tokens=entry.reasoning_tokens,
                model=str(payload.get("model") or model),
                seconds=seconds,
            )
