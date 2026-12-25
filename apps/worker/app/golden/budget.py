"""Benchmark-only accounting at the HTTP boundary, including SDK retries.

Reserve conservative input/output ceilings *before* sending. Missing usage or
ambiguous transport errors retain the reservation; they are never assumed free.
No provider key settings or production provider code are changed.
"""

from __future__ import annotations

import base64
import binascii
import contextvars
import importlib
import json
import math
import struct
import time
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path

import httpx

from ..pipeline.asr_chunks import CHUNK_MAX_SECONDS, OVERLAP_SECONDS, SINGLE_PASS_SECONDS

source_context = contextvars.ContextVar("golden_source", default="")
duration_context = contextvars.ContextVar("golden_duration", default=0.0)
# Selection method of the job being run, so every ledger entry says which
# variant paid for it (the shared ASR pass is tagged with the first variant).
variant_context = contextvars.ContextVar("golden_variant", default="")


class BudgetExceeded(RuntimeError):
    pass


def inline_video_seconds(part: dict) -> float | None:
    """The duration written in an inline mp4 (its ``mvhd`` box): a clip of 20 s
    is not reserved at the price of the hour it was cut from. None when the
    part is not an inline mp4 we can read."""
    url = str((part.get("video_url") or {}).get("url") or "")
    if not url.startswith("data:video/mp4;base64,"):
        return None
    try:
        data = base64.b64decode(url.split(",", 1)[1], validate=True)
    except (binascii.Error, ValueError):
        return None
    at = data.find(b"mvhd")
    if at < 0 or at + 36 > len(data):
        return None
    if data[at + 4] == 1:  # 64-bit times
        timescale, duration = struct.unpack(">IQ", data[at + 24:at + 36])
    else:
        timescale, duration = struct.unpack(">II", data[at + 16:at + 24])
    return duration / timescale if timescale else None


def _asr_bound() -> Decimal:
    """Ceiling of one transcription request, at whisper-1's $0.0001 per second.

    OpenRouter's observed price is 3 to 13 times lower. A source over 30 minutes
    is sent in chunks: each request is bounded by the longest chunk, not by the
    whole source again.
    """
    seconds = duration_context.get()
    if seconds <= 0:
        raise ValueError("ASR requires known source duration")
    if seconds > SINGLE_PASS_SECONDS:
        seconds = CHUNK_MAX_SECONDS + 2 * OVERLAP_SECONDS
    return Decimal(math.ceil(seconds + 1)) * Decimal("0.0001")


class Budget:
    def __init__(self, cap: str, path: Path, prices: dict, prior_entries=None):
        self.cap = Decimal(cap)
        if not Decimal("0") < self.cap <= Decimal("3"):
            raise ValueError("golden cap must be positive and at most $3")
        self.path, self.prices, self.entries = path, prices, list(prior_entries or [])
        if self.committed > self.cap:
            raise BudgetExceeded("prior attempts already exhaust this mission budget")
        if path.exists():
            raise ValueError("refusing to overwrite an existing budget ledger")
        self.save()

    @property
    def committed(self):
        return sum((Decimal(e["charged_or_reserved_usd"]) for e in self.entries), Decimal(0))

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(
            json.dumps(
                {
                    "cap_usd": str(self.cap),
                    "charged_or_reserved_usd": str(self.committed),
                    "requests": self.entries,
                },
                indent=2,
            )
        )
        temporary.chmod(0o600)
        temporary.replace(self.path)

    def reserve(self, model: str, stage: str, amount: Decimal):
        if amount <= 0 or not amount.is_finite():
            raise ValueError("invalid cost bound")
        if self.committed + amount > self.cap or any(
            e.get("bound_violation") for e in self.entries
        ):
            self.entries.append(
                {
                    "source": source_context.get(),
                    "variant": variant_context.get(),
                    "stage": stage,
                    "model": model,
                    "charged_or_reserved_usd": "0",
                    "accounting": "blocked_before_send",
                    "required_reservation_usd": str(amount),
                }
            )
            self.save()
            raise BudgetExceeded("request blocked before sending: golden budget exhausted")
        entry = {
            "source": source_context.get(),
            "variant": variant_context.get(),
            "stage": stage,
            "model": model,
            "reserved_usd": str(amount),
            "charged_or_reserved_usd": str(amount),
            "accounting": "reserved",
            "started_monotonic": time.monotonic(),
        }
        self.entries.append(entry)
        self.save()
        return entry

    def settle(self, entry, amount, accounting, **usage):
        if amount is not None:
            amount = Decimal(str(amount))
            if not amount.is_finite() or amount < 0:
                raise ValueError("invalid provider cost")
            if amount > Decimal(entry["reserved_usd"]):
                # Halt immediately; never silently claim a violated ceiling held.
                entry["bound_violation"] = True
                entry["charged_or_reserved_usd"] = str(amount)
                self.save()
                raise BudgetExceeded("provider usage exceeded conservative request bound")
            entry["charged_or_reserved_usd"] = str(amount)
        entry.update(
            accounting=accounting,
            elapsed_seconds=time.monotonic() - entry["started_monotonic"],
            **usage,
        )
        self.save()

    def quote(self, body):
        model = body["model"]
        rates = self.prices[model]  # Unknown models fail closed.

        def tokens(value):
            if isinstance(value, str):
                return len(value.encode("utf-8")) + 8
            if isinstance(value, list):
                return sum(tokens(v) for v in value)
            if isinstance(value, dict):
                if value.get("type") in {"image_url", "image"}:
                    return 4096
                if value.get("type") == "video_url":
                    seconds = inline_video_seconds(value) or duration_context.get()
                    if seconds <= 0:
                        raise ValueError("video cost requires known duration")
                    # >3x documented default 1 fps video+audio tokenization.
                    return math.ceil(seconds + 1) * 1024
                return sum(tokens(v) for v in value.values())
            return 0

        input_bound = tokens(body.get("messages", [])) + tokens(body.get("system", "")) + 1024
        output_bound = int(body["max_tokens"])
        amount = (
            Decimal(input_bound) * Decimal(str(rates["input"]))
            + Decimal(output_bound) * Decimal(str(rates["output"]))
        ) * Decimal("1.1")
        if any(
            v.get("type") == "video_url"
            for m in body.get("messages", [])
            for v in (m.get("content") if isinstance(m.get("content"), list) else [])
        ):
            stage = "judge"
        elif model.startswith("qwen/"):
            stage = "vision_cheap"
        elif "image_url" in json.dumps(body.get("messages", [])):
            stage = "vision_deep"
        else:
            stage = "text"
        return model, stage, amount

    @contextmanager
    def intercept(self):
        budget = self
        clients = [httpx.AsyncClient]
        try:
            clients.append(importlib.import_module("httpx2").AsyncClient)
        except ImportError:
            pass
        originals = [(client, client.send) for client in clients]

        async def send(original, client, request, *args, **kwargs):
            host = request.url.host
            if request.method != "POST" or host not in {
                "api.openai.com",
                "openrouter.ai",
                "api.anthropic.com",
            }:
                return await original(client, request, *args, **kwargs)
            if host == "api.openai.com" and request.url.path == "/v1/audio/transcriptions":
                model, stage, bound = "whisper-1", "transcription", _asr_bound()
            elif host == "openrouter.ai" and request.url.path.endswith("/audio/transcriptions"):
                # OpenRouter STT (production ASR): settled on the usage.cost the
                # reply carries.
                model, stage, bound = "openrouter_stt", "transcription", _asr_bound()
            elif request.url.path.endswith(("/chat/completions", "/messages")):
                body = json.loads(await request.aread())
                model, stage, bound = budget.quote(body)
            else:
                raise BudgetExceeded("unaccounted paid endpoint blocked")
            entry = budget.reserve(model, stage, bound)
            try:
                response = await original(client, request, *args, **kwargs)
                await response.aread()
            except BaseException:
                budget.settle(entry, None, "uncertain_transport_upper_bound")
                raise
            if response.status_code in {400, 401, 403, 404, 413, 422, 429}:
                budget.settle(entry, 0, "rejected_http", status=response.status_code)
                return response
            try:
                data = response.json()
                usage = data.get("usage", {})
                if (
                    stage == "transcription" and host == "api.openai.com"
                    and response.is_success and "duration" in data
                ):
                    amount = Decimal(math.ceil(float(data["duration"]))) * Decimal("0.0001")
                    budget.settle(
                        entry, amount, "asr_duration_tariff", duration_seconds=data["duration"]
                    )
                elif host == "openrouter.ai" and usage.get("cost") is not None:
                    budget.settle(
                        entry,
                        usage["cost"],
                        "provider_reported",
                        generation_id=data.get("id"),
                        resolved_model=data.get("model"),
                        usage=usage,
                    )
                elif host == "api.anthropic.com" and response.is_success and usage:
                    rates = budget.prices[model]
                    amount = Decimal(usage.get("input_tokens", 0)) * Decimal(
                        str(rates["input"])
                    ) + Decimal(usage.get("output_tokens", 0)) * Decimal(str(rates["output"]))
                    # No prompt caching is requested by the production adapter.
                    if usage.get("cache_creation_input_tokens") or usage.get(
                        "cache_read_input_tokens"
                    ):
                        budget.settle(entry, None, "cached_usage_upper_bound", usage=usage)
                    else:
                        budget.settle(
                            entry,
                            amount,
                            "usage_tariff",
                            usage=usage,
                            resolved_model=data.get("model"),
                        )
                else:
                    budget.settle(
                        entry, None, "missing_usage_upper_bound", status=response.status_code
                    )
            except (ValueError, KeyError, TypeError):
                budget.settle(entry, None, "invalid_usage_upper_bound")
            return response

        def wrap(original):
            async def guarded(client, request, *args, **kwargs):
                return await send(original, client, request, *args, **kwargs)

            return guarded

        for client, original in originals:
            client.send = wrap(original)
        try:
            yield
        finally:
            for client, original in originals:
                client.send = original
