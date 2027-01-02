"""The editor's one door to the models. What a video paid for is never bought twice: the next
attempt starts from the same transcript, asks the same questions in the same words, and reads its
answers back from the memory of the job."""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from collections import defaultdict
from collections.abc import Sequence
from itertools import count
from typing import Any, NoReturn

import structlog

from ...models import JobContext
from ...provider_probe import provider_answers
from ...providers.base import LLMCallResult, LLMProvider, ProviderError
from ...settings import Settings
from ..failures import account_refused, provider_unavailable
from ..job_memory import JobMemory
from ..model_trace import TracedProvider
from .campaign import SEARCHES
from .run import OPENING, Step

log = structlog.get_logger()

TIMEOUT = 300.0  # seconds for one answer: the longest ones seen took two minutes
WAITS = (20.0, 60.0, 120.0)  # seconds between two tries of a question nobody answers
PATIENCE = 900.0  # seconds after which one question is not asked again
FORBIDDEN = 403  # this question, or everything we ask: only another question can tell
CAMPAIGN_EFFORT, CAMPAIGN_TOKENS = "medium", 20_000
# Dollars that one video may spend on questions: three times the dearest one ever made.
MOST_USD = 12.0


class Away(Exception):
    """The provider answers nobody, or refuses our account. The attempt stops there: without this
    answer a clip would go out with a part missing, and the next attempt buys nothing twice."""

    status_code = 503  # an outage, for whoever ends the attempt (failures.py), even behind a 403


class Spent(Exception):
    """This video has cost as much as one may. It stops for good: another attempt reads the same
    answers back, and starts from the same bill."""


class Door:
    """Every question of the editor and of the campaign, to the model that answers it. The price of
    an answer is counted on the video even when it is read back: it was paid for."""

    def __init__(
        self,
        ctx: JobContext,
        memory: JobMemory,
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
        self._places: defaultdict[str, set[int]] = defaultdict(set)  # taken, for the same words
        self._out: set[asyncio.Future[LLMCallResult]] = set()  # sent, and not answered yet
        self._gone: ProviderError | None = None  # why nothing more is asked in this attempt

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
        no good: it gets a second one, not the first again. A question nobody answered leaves its
        place to the next one that asks the same words: that answer is the one read back."""
        words = [question[part] for part in ("model", "effort", "searches", "system", "user")]
        key = hashlib.sha256(json.dumps(words).encode()).hexdigest()[:32]
        taken = self._places[key]
        place = next(n for n in count(1) if n not in taken)
        taken.add(place)
        name = f"{step}-{key}-{place}"
        answer = _kept(self._memory.read(name))
        if answer is None:
            provider = TracedProvider(self._provider, self._ctx, stage, step)
            try:
                result = await self._think(provider, step, about, question)
            except ProviderError:
                taken.discard(place)
                raise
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
        """A provider that went away is asked again for a while. One that refuses our account is
        not. When it answers others and not this question, or when the answer cannot be used, it is
        a ProviderError: whoever asked may go on without it."""
        started, waits = time.monotonic(), list(self._waits)
        while True:
            if self._gone:
                await self._stop(step, self._gone)
            if self._ctx.analysis_cost_usd >= MOST_USD:
                if self._out:  # paid for too: their price is part of what the video cost
                    await asyncio.wait(set(self._out), timeout=TIMEOUT)
                raise Spent(f"{step}: {self._ctx.analysis_cost_usd:.2f} $ already")
            asked = asyncio.ensure_future(provider.think_json(**question))
            self._out.add(asked)
            asked.add_done_callback(self._out.discard)
            try:
                return await asked
            except ProviderError as exc:
                self._pay(exc.cost_usd, exc.tokens_in + exc.tokens_out)
                forbidden = exc.status_code == FORBIDDEN
                if not (forbidden or provider_unavailable(exc)):
                    raise
                late = not waits or time.monotonic() - started + waits[0] > PATIENCE
                if account_refused(exc) or (
                    (forbidden or late) and not await provider_answers()
                ):
                    await self._stop(step, exc)
                if forbidden or late:
                    log.warning("v4.left_out", step=step, about=about, why=exc.kind)
                    raise
                log.warning("v4.asked_again", step=step, about=about, wait=waits[0], why=exc.kind)
            await asyncio.sleep(waits.pop(0))

    async def _stop(self, step: str, gone: ProviderError) -> NoReturn:
        """Nothing more is asked, and what is on its way is let in first: dropped with this
        attempt, it would be asked again by the next one, which would get no further."""
        self._gone = self._gone or gone
        if self._out:
            await asyncio.wait(set(self._out), timeout=TIMEOUT)
        raise Away(f"{step}: {self._gone}") from self._gone

    def _pay(self, cost_usd: float, tokens: int) -> None:
        self._ctx.analysis_cost_usd += cost_usd
        self._ctx.analysis_tokens += tokens


def _kept(page: Any) -> dict[str, Any] | None:
    """A page of the memory, when it is an answer as this door writes them. One that another
    version wrote, or that the disk damaged, cannot be read: it is asked again."""
    if page is None:
        return None
    try:
        return {
            "payload": page["payload"],
            "links": [str(link) for link in page["links"]],
            "tokens": int(page["tokens"]),
            "cost_usd": float(page["cost_usd"]),
        }
    except (KeyError, TypeError, ValueError) as exc:
        log.warning("v4.answer_not_read", error=type(exc).__name__)
        return None
