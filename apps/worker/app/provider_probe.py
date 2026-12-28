"""Do the services a video needs answer right now? Asked with the smallest question there is.

An outage belongs to the queue, not to the video that met it. When this question gets no answer
either, no video can be made here: they all wait, and none of them loses an attempt. When it gets
one, whatever stopped the video comes from the video.
"""

from __future__ import annotations

import asyncio

import structlog

from .pipeline.failures import provider_unavailable
from .pipeline.transcribe import hear_a_silence
from .providers import OpenRouterProvider
from .settings import get_settings

log = structlog.get_logger()

# Twenty times what a few words take. A provider slower than that would not serve a video.
ANSWER_SECONDS = 10.0
# As much as the largest questions of the editor may answer. OpenRouter holds that price on our
# balance: one too low for a clip is found out here, and not by a video fetched for nothing.
EDITOR_TOKENS = 32_000

_asking: asyncio.Task[bool] | None = None


async def provider_answers() -> bool:
    """Never raises. Those who ask while a question is out share its answer.

    Only a refusal or a silence counts against the provider: any answer, even a wrong one,
    says that somebody is there.
    """
    global _asking
    if _asking is None or _asking.done():
        _asking = asyncio.create_task(_ask_everybody())
    return await asyncio.shield(_asking)


def _nobody_there(answer: object) -> bool:
    """These few words offend nobody: refused, they say that our account may not ask."""
    return isinstance(answer, TimeoutError) or (
        isinstance(answer, Exception)
        and (provider_unavailable(answer) or getattr(answer, "status_code", None) == 403)
    )


async def _ask_everybody() -> bool:
    settings = get_settings()
    if settings.has_full_fallback:
        return True  # another provider makes the videos meanwhile
    room = {"max_tokens": EDITOR_TOKENS} if settings.selection_method == "v4" else {}
    questions = {model: _say_yes(model, **room) for model in settings.needed_models}
    if settings.asr_backend == "openrouter":
        questions[settings.openrouter_transcribe_model] = hear_a_silence()
    answers = await asyncio.gather(
        *(asyncio.wait_for(question, ANSWER_SECONDS) for question in questions.values()),
        return_exceptions=True,
    )
    silent = {
        model: type(answer).__name__
        for model, answer in zip(questions, answers, strict=True)
        if _nobody_there(answer)
    }
    if silent:
        log.warning("provider.silent", models=silent)
    return not silent


async def _say_yes(model: str, **room: int) -> None:
    await OpenRouterProvider(timeout_seconds=ANSWER_SECONDS).ping(model, **room)
