"""Do the services a video needs answer right now? Asked with the smallest question there is.

An outage belongs to the queue, not to the video that met it. When this question gets no answer
either, no video can be made here: they all wait, and none of them loses an attempt. When it gets
one, whatever stopped the video comes from the video.
"""

from __future__ import annotations

import asyncio
import tempfile
import wave

import structlog

from .pipeline.failures import provider_unavailable
from .pipeline.transcribe import transcribe
from .providers import OpenRouterProvider
from .settings import get_settings

log = structlog.get_logger()

# Twenty times what a few words take. A provider slower than that would not serve a video.
ANSWER_SECONDS = 10.0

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
    questions = {model: _say_yes(model) for model in settings.needed_models}
    if settings.asr_backend == "openrouter":
        questions[settings.openrouter_transcribe_model] = _hear_a_silence()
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


async def _say_yes(model: str) -> None:
    await OpenRouterProvider(timeout_seconds=ANSWER_SECONDS).ping(model)


async def _hear_a_silence() -> None:
    """One second of it, through the same door as the sound of a video."""
    with tempfile.NamedTemporaryFile(suffix=".wav") as sound:
        with wave.open(sound, "wb") as silence:
            silence.setnchannels(1)
            silence.setsampwidth(2)
            silence.setframerate(16_000)
            silence.writeframes(bytes(2 * 16_000))
        sound.flush()
        await transcribe(sound.name)
