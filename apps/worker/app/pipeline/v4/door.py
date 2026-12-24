"""The editor's one door to the models, and the memory of what a video already paid for.

An attempt can stop half way: the worker restarts, a provider goes away. The next one starts from
the same transcript, so it asks the same questions in the same words. Every answer is kept until the
video ends for good, and read back instead of being bought twice.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import shutil
import time
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import structlog

from ...models import JobContext
from ...providers.base import LLMCallResult, LLMProvider, ProviderError
from ...settings import Settings
from ..failures import account_refused, provider_unavailable
from ..model_trace import TracedProvider
from .campaign import SEARCHES
from .run import OPENING, Step

log = structlog.get_logger()

TIMEOUT = 300.0  # seconds for one answer: the longest ones seen took two minutes
WAITS = (20.0, 60.0, 120.0)  # seconds between two tries of a question nobody answers
PATIENCE = 900.0  # seconds after which one question is not asked again
CAMPAIGN_EFFORT, CAMPAIGN_TOKENS = "medium", 20_000


class Memory:
    """The papers of one video, kept from one attempt to the next. A disk that fails costs money,
    never the video: what cannot be read is asked again."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder

    def read(self, name: str) -> Any:
        try:
            return json.loads((self.folder / f"{name}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def write(self, name: str, value: Any) -> None:
        path = self.folder / f"{name}.json"
        half = path.with_suffix(".half")
        try:
            self.folder.mkdir(parents=True, exist_ok=True, mode=0o700)
            half.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
            os.replace(half, path)
        except (OSError, ValueError) as exc:
            log.warning("v4.memory_not_written", name=name, error=type(exc).__name__)

    def forget(self) -> None:
        shutil.rmtree(self.folder, ignore_errors=True)


class Door:
    """Every question of the editor and of the campaign, to the model that answers it. The price of
    an answer is counted on the video even when it is read back: it was paid for."""

    def __init__(
        self,
        ctx: JobContext,
        memory: Memory,
        provider: LLMProvider,
        settings: Settings,
        *,
        waits: Sequence[float] = WAITS,
    ) -> None:
        self._ctx = ctx
        self._memory = memory
        self._provider = provider
        self._settings = settings
        self._waits = tuple(waits)
        self._asked: Counter[str] = Counter()

    async def editor(self, step: Step, system: str, text: str, about: str) -> Any:
        """What `run.Desk` sends its questions through."""
        begins = step.name == OPENING.name
        answer = await self._answer(
            "editor_opening" if begins else "editor",
            step.name,
            about,
            model=self._settings.editor_opening_model if begins else self._settings.editor_model,
            system=system,
            user=text,
            effort=step.effort,
            max_tokens=step.max_tokens,
            searches=SEARCHES[1] if step.web else 0,
        )
        return answer["payload"]

    async def campaign(self, system: str, text: str, web: bool) -> tuple[Any, tuple[str, ...]]:
        """What `campaign.prepare` asks through: the answer, and the pages it was given to read."""
        answer = await self._answer(
            "campaign",
            "campaign",
            "web" if web else "page",
            model=self._settings.campaign_model,
            system=system,
            user=text,
            effort=CAMPAIGN_EFFORT,
            max_tokens=CAMPAIGN_TOKENS,
            searches=SEARCHES[1] if web else 0,
        )
        return answer["payload"], tuple(answer["links"])

    async def _answer(self, stage: str, step: str, about: str, **question: Any) -> dict[str, Any]:
        """The second time a question is asked in one attempt, it is because its first answer was
        no good: it gets a second one, not the first again."""
        words = [question[part] for part in ("model", "effort", "searches", "system", "user")]
        key = hashlib.sha256(json.dumps(words).encode()).hexdigest()[:32]
        self._asked[key] += 1
        name = f"{step}-{key}-{self._asked[key]}"
        answer = self._memory.read(name)
        if answer is None:
            provider = TracedProvider(self._provider, self._ctx, stage, step)
            result = await self._think(provider, step, about, question)
            answer = {
                "payload": result.payload,
                "links": list(result.links),
                "tokens": result.tokens_total,
                "cost_usd": result.cost_usd,
            }
            self._memory.write(name, answer)
        self._pay(answer["cost_usd"], answer["tokens"])
        return answer

    async def _think(
        self, provider: LLMProvider, step: str, about: str, question: dict[str, Any]
    ) -> LLMCallResult:
        """A provider that went away is asked again for a while. One that refuses is not."""
        started, waits = time.monotonic(), list(self._waits)
        while True:
            try:
                return await provider.think_json(**question)
            except ProviderError as exc:
                self._pay(exc.cost_usd, exc.tokens_in + exc.tokens_out)
                gone = provider_unavailable(exc) and not account_refused(exc)
                if not gone or not waits or time.monotonic() - started + waits[0] > PATIENCE:
                    raise
                log.warning("v4.asked_again", step=step, about=about, wait=waits[0], why=exc.kind)
            await asyncio.sleep(waits.pop(0))

    def _pay(self, cost_usd: float, tokens: int) -> None:
        self._ctx.analysis_cost_usd += cost_usd
        self._ctx.analysis_tokens += tokens
