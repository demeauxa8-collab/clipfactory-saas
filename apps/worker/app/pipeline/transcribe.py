from __future__ import annotations

import asyncio
import itertools
import json
import os
import re
import tempfile
import wave
from collections.abc import Awaitable, Callable, Sequence
from contextlib import suppress
from dataclasses import asdict

import httpx
import structlog
from openai import AsyncOpenAI

from ..models import JobContext, Transcript, TranscriptSentence, TranscriptWord
from ..providers.openrouter import NoRoom, own_words, refusal, when_there_is_room
from ..settings import get_settings
from . import asr_chunks
from .asr_languages import whisper_language
from .ffmpeg import _run, probe_duration_seconds
from .job_memory import SAME_VIDEO_SECONDS, JobMemory
from .model_trace import record_call

log = structlog.get_logger()


# --- French elision repair -------------------------------------------------
# ASRs split elisions in two ways, and both reached the captions:
# - whisper-1 drops the apostrophe: "J", "ai" for "j'ai", "quelqu", "un";
# - whisper-large-v3 (OpenRouter) keeps it on the second token: "C", "'est",
#   "d", "'arriver" (251 such tokens on the October reference source), or on
#   the first one: "quelqu'", "un".
# We stitch them back with the typographic apostrophe so the LLM prompt text
# and the burned-in captions read "C'est", not "C 'EST" or "QUELQU UN".
#
# Whisper's own word splitter does the same at hyphens, "%" and decimals: " peut"
# + "-être", " C" + "'est" + "-à" + "-dire", " 70" + "%", " 4" + ",9". It opens
# every real word with a space, so a token without one goes on with the word
# before it (_continues_word). Providers that do not mark word starts that way
# (Together, Groq) do not split words either.
_APOSTROPHE = "’"  # noqa: RUF001 (typographic apostrophe is intentional data)
_APOSTROPHES = "'’"  # noqa: RUF001
_HYPHENS = "-\u2010\u2011"
_UNITS = "%€$£°"
# edl_captions refuses a longer token, and the whole clip with it.
MAX_JOINED_CHARS = 25
_LAST_LETTERS = re.compile(r"[^\W\d_]*$")
_ELIDED_TOKENS = frozenset(
    {"j", "l", "d", "c", "s", "n", "m", "t", "qu", "jusqu", "puisqu", "lorsqu",
     "quelqu", "presqu"}
)
# English clitics large-v3 also detaches ("it" + "'s", "don" + "'t").
_ENGLISH_CLITICS = frozenset({"s", "t", "re", "ve", "ll", "d", "m"})
# Vowels (+ h muet) that trigger elision when they open the following word.
_ELISION_VOWELS = "aeiouyéèêëàâîïôûùh"


def _elision_starts_with_vowel(word: str) -> bool:
    w = word.strip()
    return bool(w) and w[0].lower() in _ELISION_VOWELS


def _merge_two(a: TranscriptWord, b: TranscriptWord) -> TranscriptWord:
    return TranscriptWord(
        word=_joined(a.word, b.word),
        start=a.start,
        end=b.end,
        probability=min(p for p in (a.probability, b.probability) if p is not None)
        if a.probability is not None or b.probability is not None else None,
    )


def _joined(cur: str, nxt: str) -> str:
    left, right = cur.strip(), nxt.strip()
    if right[0] in _HYPHENS + _UNITS + ".,":
        return left + right
    return f"{left.rstrip(_APOSTROPHES)}{_APOSTROPHE}{right.lstrip(_APOSTROPHES)}"


def _continues_word(cur: str, nxt: str) -> bool:
    """Does ``nxt`` go on with ``cur``, in a reply that opens words with a space?

    Never two numbers read out one after the other: "10" + "-12", "2" + "-3h".
    """
    left, right = cur.strip(), nxt.strip()
    if nxt[:1].isspace() or not left or not right:
        return False
    if right[0] in _HYPHENS:
        if right[1:2].isdigit():  # "Covid" + "-19"
            return left[-1].isalpha() and not any(ch.isdigit() for ch in left)
        return right[1:2].isalpha() and left[-1].isalnum()
    if right[0] in ".,":
        return right[1:2].isdigit() and left[-1].isdigit()
    return right[0] in _UNITS and left[-1].isdigit()


def _joins_elision(cur: str, nxt: str) -> bool:
    """Do these two ASR tokens spell one elided word?"""
    left, right = cur.strip(), nxt.strip()
    if not left or not right:
        return False
    bare_left = left.rstrip(_APOSTROPHES).lower()
    # What the apostrophe follows: "c" in "- C", "aujourd" in "qu'aujourd".
    last = _LAST_LETTERS.search(bare_left).group()
    if right[0] in _APOSTROPHES:
        clitic = right.lstrip(_APOSTROPHES)
        if not clitic:  # "j" + "'", and "ai" comes next
            return last in _ELIDED_TOKENS or last == "aujourd"
        if not clitic[0].isalpha():
            return False
        # "C" + "'est", "d" + "'arriver", "aujourd" + "'hui", "it" + "'s".
        return (
            last in _ELIDED_TOKENS
            or last == "aujourd"
            or (clitic.lower().rstrip(".,?!…") in _ENGLISH_CLITICS and left[-1].isalpha())
        )
    if left[-1] in _APOSTROPHES:
        # "quelqu'" + "un", "l'" + "homme".
        return last in _ELIDED_TOKENS or last == "aujourd"
    # "J" + "ai", "quelqu" + "un", "aujourd" + "hui" (no apostrophe at all).
    if last == "aujourd":
        return right.lower() == "hui"
    return bare_left in _ELIDED_TOKENS and _elision_starts_with_vowel(right)


def repair_word_clock(
    words: list[TranscriptWord],
) -> tuple[list[TranscriptWord], dict[str, float | int]]:
    """Make the word clock monotonic before anything cuts on it.

    Words must never overlap or run backwards: the EDL compiler rejects such a
    shot ("invalid source word timestamps") and the boundary check calls the
    neighbour a cut word. Some upstream providers behind OpenRouter's
    whisper-large-v3 return both errors routinely. Measured on one episode
    (2026-12-21, 2,876 words): 75 word ends running 50 ms to 0.96 s over the
    next word and 81 starts earlier than the previous word's; another
    provider's pass on the same audio, the same day, had none. The patterns:

    1. a word, mostly sentence-final, whose end runs over the next word's
       start: the end is trimmed to that start (the next start is trusted);
    2. a word whose start jumps back before the previous word's start (about
       0.5 s, a few words into a sentence): it starts where the previous word
       ends (the running order is trusted, the word's own end is kept).

    A word squeezed to zero length is given a real span afterwards by
    repair_zero_duration_words. A clean clock comes back unchanged. Returns
    new objects and counts for the log.
    """
    out = [
        TranscriptWord(word=w.word, start=w.start, end=max(w.end, w.start),
                       probability=w.probability)
        for w in words
    ]
    trimmed = moved = 0
    max_shift = 0.0
    for prev, cur in itertools.pairwise(out):
        if cur.start < prev.start:
            max_shift = max(max_shift, prev.end - cur.start)
            cur.start = prev.end
            cur.end = max(cur.end, cur.start)
            moved += 1
        elif cur.start < prev.end:
            max_shift = max(max_shift, prev.end - cur.start)
            prev.end = cur.start
            trimmed += 1
    return out, {"trimmed_ends": trimmed, "moved_starts": moved,
                 "max_shift_s": round(max_shift, 3)}


def merge_french_elisions(words: list[TranscriptWord]) -> list[TranscriptWord]:
    """Rebuild the words that ASRs split: elisions, clitics, compounds, decimals.

    Pure function: returns a new list; the input words are never mutated. An
    elidable token ("j", "l", "qu", "quelqu", …) is fused with the next token
    when it continues the same word — vowel-initial without apostrophe
    ("J" + "ai"), or carrying the apostrophe on either side ("C" + "'est",
    "quelqu'" + "un") — always with U+2019. "aujourd" + "hui" becomes
    "aujourd'hui". In a reply that opens every word with a space, a hyphenated
    token without one is fused too ("peut" + "-être"). The merged word spans
    [start of the first token, end of the last one].
    """
    marked = any(w.word[:1].isspace() for w in words)
    out: list[TranscriptWord] = []
    for word in words:
        if (
            out
            and (_joins_elision(out[-1].word, word.word)
                 or (marked and _continues_word(out[-1].word, word.word)))
            and len(_joined(out[-1].word, word.word)) <= MAX_JOINED_CHARS
        ):
            out[-1] = _merge_two(out[-1], word)
        else:
            out.append(TranscriptWord(word=word.word.strip(), start=word.start, end=word.end,
                                      probability=word.probability))
    return out


# --- Lone signs ----------------------------------------------------------------
_OPENING_SIGNS = "«“„([{¿¡"
_NO_SPACE_BEFORE = ".,…)]}”’\"'"  # noqa: RUF001 (curly quotes are intentional data)
_THOUSANDS = re.compile(r"(?<!\d)\d{1,3} \d{3}\W*$")
_TOUCHING_SECONDS = 0.3


def attach_lone_signs(words: list[TranscriptWord]) -> list[TranscriptWord]:
    """Put "?", "»", "%" or the "000" of "10 000" with the word they belong to.

    French writes a space before "? ! : » %", after "«" and between thousands, so
    ASRs time them as words: 248 lone signs among the 18,782 words of the 83-minute
    reference source. Captions opened on them, and so did a delivered clip. An
    opening sign joins the next word, the rest the previous one, and the text reads
    as it did. The sign's time goes to the previous word when they touch: what
    counts as speech or as silence does not change. Pure function.
    """
    out: list[TranscriptWord] = []
    opening = ""
    for word in words:
        text = word.word.strip()
        sign = not any(ch.isalnum() for ch in text)
        before = out[-1] if out else None
        touching = before is not None and word.start - before.end <= _TOUCHING_SECONDS
        if sign and text[-1:] in _OPENING_SIGNS:
            opening += text
            if touching:
                before.end = max(before.end, word.end)
            continue
        if before is None and sign:
            continue
        if before is not None and (sign or not opening):
            tight = text[0] in _NO_SPACE_BEFORE or (text[0] == "»" and before.word[-1] in ".!?…")
            joined = f"{before.word}{'' if tight else ' '}{text}"
            if len(joined) <= MAX_JOINED_CHARS and (
                sign or (touching and _THOUSANDS.search(joined))
            ):
                before.word = joined
                if touching:
                    before.end = max(before.end, word.end)
                continue
        if opening:
            joined = f"{opening}{' ' if opening[-1] == '«' else ''}{text}"
            text = joined if len(joined) <= MAX_JOINED_CHARS else text
            opening = ""
        out.append(TranscriptWord(word=text, start=word.start, end=word.end,
                                  probability=word.probability))
    return out or list(words)


# --- Hallucinated opening ------------------------------------------------------
# Whisper invents captions over music or silence at the start of a video. Real
# whisper-large-v3 output of the October reference source opened on "...",
# "Sous-titrage ST' 501" and "Merci." (24 s of junk before the first real word).
# Only the LEADING run of such segments is removed: the same "Merci." later in
# the video is speech.
_HALLUCINATED_SEGMENT_RES = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"^sous[- ]?titr(age|es?|és?)\b",
        r"amara\.org",
        r"^merci( beaucoup)?( à tous)?[.!…]*$",
        r"^merci d'avoir regard",
        r"^(thank you|thanks)( (so much|very much|for watching))?[.!…]*$",
        r"^subtitles? (by|from)\b",
        r"^transcri(bed|ption) by\b",
        r"^\[?(musique|music|applaudissements|applause)\]?$",
    )
)
_HEAD_WINDOW_SECONDS = 90.0


def _normalized_chars(text: str) -> str:
    return "".join(ch for ch in text.casefold() if ch.isalnum())


def _is_hallucinated_head(text: str) -> bool:
    stripped = text.strip()
    if not _normalized_chars(stripped):
        return True  # "...", "♪", "-"
    return any(pattern.search(stripped) for pattern in _HALLUCINATED_SEGMENT_RES)


def drop_hallucinated_head(
    words: list[TranscriptWord], sentences: list[TranscriptSentence]
) -> tuple[list[TranscriptWord], list[TranscriptSentence], list[str]]:
    """Remove the leading run of known Whisper hallucinations (words + segments).

    Words are matched to the junk by TEXT, not time: large-v3's word clocks can
    lie outside their own segment ("Sous" at 18.32 s in a segment ending at
    18.46 s that started at 3.18 s). Returns (words, sentences, removed_texts).
    """
    head: list[TranscriptSentence] = []
    for sentence in sentences:
        if sentence.start > _HEAD_WINDOW_SECONDS or not _is_hallucinated_head(sentence.text):
            break
        head.append(sentence)
    if not head:
        return words, sentences, []
    target = "".join(_normalized_chars(sentence.text) for sentence in head)
    consumed, matched = 0, ""
    for word in words:
        piece = _normalized_chars(word.word)
        if piece and not target.startswith(matched + piece):
            break
        matched += piece
        consumed += 1
        if matched == target:
            break
    if matched != target:
        # The words do not spell the junk: keep everything rather than guess.
        return words, sentences, []
    return words[consumed:], sentences[len(head):], [sentence.text for sentence in head]


# 64 kbps constant bitrate (_extract_audio): the file size gives the duration.
AUDIO_BYTES_PER_SECOND = 8_000
# Waits before the second and third try of one request, transient failures only.
RETRY_WAITS_SECONDS = (2.0, 10.0)
# Three providers serve whisper-large-v3 behind OpenRouter, and they do not hear
# the same thing. One noisy 18-minute vlog (2026-12-22): 2,767 to 2,771 words in
# every pass by DeepInfra; 2,270 by Together, with words lasting up to 13 s over
# passages it had lost. On clean speech they are equal. Groq returned words that
# start before the previous one or run over the next, and onsets 60-100 ms late
# after a pause. Left free, OpenRouter asks DeepInfra and, when it answers 429
# (busy), hands the request to Together without a word: in its own record of
# 249 lab requests, 85 were answered by Together right after such a 429. So
# each try names the one provider allowed to answer, the cheapest first, and a
# busy provider is asked again before another one is: the last resort is never
# used without a warning in the log. Inside running speech Together's words
# start about 150 ms after DeepInfra's.
STT_PROVIDER_TRIES = ("deepinfra", "deepinfra", "together")


async def _extract_audio(src_path: str, ffmpeg_bin: str) -> str:
    """Downmix to a compact 16 kHz mono MP3.

    OpenAI's transcription endpoint caps uploads at 25 MB. Sending the raw video
    blows past that on ~10 min clips, so we strip the video track and compress
    the audio: 30 min is ~14 MB at 64 kbps, and longer sources are sent in
    chunks (see _transcribe_hosted).
    """
    fd, out_path = tempfile.mkstemp(suffix=".mp3", prefix="cf_audio_")
    os.close(fd)
    try:
        code, _, err = await _run([
            ffmpeg_bin, "-hide_banner", "-loglevel", "error", "-y", "-i", src_path,
            "-vn", "-ac", "1", "-ar", "16000", "-b:a", "64k", out_path,
        ])
        if code != 0:
            raise RuntimeError(f"ffmpeg audio extract failed: {err[-400:]}")
    except BaseException:
        os.remove(out_path)  # a failure or a canceled job leaves nothing behind
        raise
    return out_path


ZERO_DURATION_EPSILON = 1e-3


def repair_zero_duration_words(
    words: list[TranscriptWord],
    *,
    min_duration: float = 0.05,
    target_duration: float = 0.2,
) -> list[TranscriptWord]:
    """Give whisper's zero-length words a real, non-overlapping time span.

    whisper-1 sometimes returns ``start == end`` for short words (often packed
    against a neighbour). Captions and cut snapping then see a word that is never
    on screen. Deterministic repair, per run of consecutive zero-length words:

    1. the run may use the room between the previous word's end and the next
       word's start, at most ``target_duration`` per word, centred on the
       original timestamp (a word never swallows a long silence);
    2. if that room is below ``min_duration`` per word, time is borrowed from
       the neighbours, each keeping at least ``min_duration`` itself;
    3. the resulting span is split evenly across the run.

    Words with a positive duration are only touched when they lend time. If no
    room can be found at all, the run is left unchanged. Returns new objects.
    """
    out = [
        TranscriptWord(word=w.word, start=w.start, end=w.end, probability=w.probability)
        for w in words
    ]
    i = 0
    while i < len(out):
        if out[i].end - out[i].start >= ZERO_DURATION_EPSILON:
            i += 1
            continue
        j = i
        while j + 1 < len(out) and out[j + 1].end - out[j + 1].start < ZERO_DURATION_EPSILON:
            j += 1
        n = j - i + 1
        prev = out[i - 1] if i > 0 else None
        nxt = out[j + 1] if j + 1 < len(out) else None
        run_lo = min(w.start for w in out[i : j + 1])
        run_hi = max(w.end for w in out[i : j + 1])
        lo = prev.end if prev else max(0.0, run_lo - n * target_duration)
        hi = nxt.start if nxt else run_hi + n * target_duration
        if hi < lo:
            hi = lo
        want = n * target_duration
        center = min(max((run_lo + run_hi) / 2, lo), hi)
        a = max(lo, center - want / 2)
        b = min(hi, center + want / 2)
        if b - a < want:
            a = max(lo, b - want)
        if b - a < want:
            b = min(hi, a + want)
        need = n * min_duration
        if b - a < need and prev is not None:
            slack = max(0.0, prev.end - prev.start - min_duration)
            take = min(slack, need - (b - a))
            if take > 0 and a <= prev.end + 1e-9:
                prev.end -= take
                a = prev.end
        if b - a < need and nxt is not None:
            slack = max(0.0, nxt.end - nxt.start - min_duration)
            take = min(slack, need - (b - a))
            if take > 0 and b >= nxt.start - 1e-9:
                nxt.start += take
                b = nxt.start
        if b - a >= ZERO_DURATION_EPSILON * n:
            step = (b - a) / n
            for k in range(n):
                out[i + k].start = a + k * step
                out[i + k].end = a + (k + 1) * step
        i = j + 1
    return out


def _field(obj: object, name: str) -> object:
    """Read a field off a verbose_json entry, dict or pydantic object alike."""
    if isinstance(obj, dict):
        return obj.get(name)
    return getattr(obj, name, None)


def parse_sentences(raw_segments: object) -> list[TranscriptSentence]:
    """Turn the verbose_json "segments" list into punctuated sentences.

    Defensive on purpose: one malformed entry must not cost us the whole list,
    and an ASR that returns no segments at all simply yields [] (the boundary
    detector then falls back to inter-word gaps).
    """
    out: list[TranscriptSentence] = []
    if not isinstance(raw_segments, (list, tuple)):
        return out
    for seg in raw_segments:
        try:
            text = str(_field(seg, "text") or "").strip()
            start = float(_field(seg, "start"))  # type: ignore[arg-type]
            end = float(_field(seg, "end"))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            continue
        if not text or end <= start:
            continue
        out.append(TranscriptSentence(text=text, start=start, end=end))
    out.sort(key=lambda s: (s.start, s.end))
    return out


def build_transcript(
    *, text: str, raw_words: object, raw_segments: object,
    language: str | None, backend: str, opening: bool = True,
) -> Transcript:
    """Apply the same word and sentence cleanup to every ASR provider.

    ``opening`` is False for a chunk that starts while somebody speaks: a
    "Merci." there is speech, not an invented caption.
    """
    language = whisper_language(language) or language
    words: list[TranscriptWord] = []
    for entry in raw_words if isinstance(raw_words, (list, tuple)) else []:
        try:
            probability = _field(entry, "probability")
            words.append(TranscriptWord(
                word=str(_field(entry, "word") or ""),
                start=float(_field(entry, "start")),  # type: ignore[arg-type]
                end=float(_field(entry, "end")),  # type: ignore[arg-type]
                probability=float(probability) if probability is not None else None,
            ))
        except (TypeError, ValueError):
            continue
    words, clock = repair_word_clock([w for w in words if w.word.strip()])
    if clock["trimmed_ends"] or clock["moved_starts"]:
        log.warning("transcribe.word_clock_repaired", backend=backend, words=len(words),
                    **clock)
    words = repair_zero_duration_words(merge_french_elisions(words))
    sentences = parse_sentences(raw_segments)
    removed: list[str] = []
    if opening:
        words, sentences, removed = drop_hallucinated_head(words, sentences)
    if removed:
        log.warning("transcribe.hallucinated_head_removed", backend=backend,
                    segments=len(removed), texts=[text[:60] for text in removed])
    words = attach_lone_signs(words)
    log.info("transcribe.done", backend=backend, words=len(words),
             sentences=len(sentences), language=language)
    if not sentences:
        log.warning("transcribe.no_sentences", backend=backend)
    return Transcript(text=text, words=words, language=language,
                      sentences=sentences, asr_backend=backend)


async def _transcribe_openai(
    audio_path: str, settings: object, language: str | None = None,
    opening: bool = True,
) -> Transcript:
    # Generous timeout + retries: whisper-1 on a ~30 min clip can be slow, and a
    # single transient timeout should not fail the whole job.
    client = AsyncOpenAI(api_key=settings.openai_api_key, timeout=180.0, max_retries=3)

    with open(audio_path, "rb") as fh:
        resp = await client.audio.transcriptions.create(
            file=fh, model=settings.openai_transcribe_model,
            response_format="verbose_json", timestamp_granularities=["word", "segment"],
            **({"language": language} if language else {}),
        )
    return build_transcript(text=getattr(resp, "text", "") or "",
                            raw_words=getattr(resp, "words", None),
                            raw_segments=getattr(resp, "segments", None),
                            language=getattr(resp, "language", None), backend="openai",
                            opening=opening)


class NoSpeechError(RuntimeError):
    """The ASR heard nobody: neither text nor words came back."""

    def __init__(self) -> None:
        super().__init__("transcription_no_speech")


class TranscriptionHTTPError(RuntimeError):
    def __init__(self, status_code: int) -> None:
        super().__init__(f"openrouter_transcription_http_{status_code}")
        self.status_code = status_code


async def _ask_openrouter(
    audio_path: str, settings: object, language: str | None, providers: Sequence[str],
) -> dict:
    """OpenAI-compatible multipart request, verbose_json reply. Nobody but ``providers`` may
    answer it.

    ``language`` (ISO 639-1) pins the spoken language: without it large-v3
    translated a French source into English on the October experiment.
    """
    provider = " or ".join(providers)
    url = settings.openrouter_base_url.rstrip("/") + "/audio/transcriptions"
    headers = {"Authorization": f"Bearer {settings.openrouter_api_key}"}
    data = {
        "model": settings.openrouter_transcribe_model,
        "response_format": "verbose_json",
        "timestamp_granularities[]": ["word", "segment"],
        "provider": json.dumps(
            {"only": list(providers), "allow_fallbacks": len(providers) > 1}),
    }
    if language:
        data["language"] = language
    # A provider stops at 60 s: a reply still missing after 120 s will not come.
    async with httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=20.0)) as client:
        with open(audio_path, "rb") as fh:
            try:
                resp = await client.post(
                    url, headers=headers, data=data,
                    files={"file": (os.path.basename(audio_path), fh, "audio/mpeg")},
                )
            except httpx.TransportError as exc:
                log.warning("transcribe.unreachable", provider=provider,
                            error_type=type(exc).__name__)
                raise
    try:
        payload = resp.json()
    except ValueError:
        payload = None
    error = payload.get("error") if isinstance(payload, dict) else None
    if resp.status_code != 200 or error or not isinstance(payload, dict):
        log.warning("transcribe.refused", provider=provider, status=resp.status_code,
                    reply=own_words(error))
        status = resp.status_code
        if status == 200:  # an upstream failure is reported inside a 200 reply as well
            code = error.get("code") if isinstance(error, dict) else None
            status = code if isinstance(code, int) else 502
        refused = refusal("transcription", error, status, resp.headers.get("retry-after"))
        if isinstance(refused, NoRoom):
            raise refused
        raise TranscriptionHTTPError(refused.status_code)
    usage = payload.get("usage") or {}
    log.info("transcribe.request", provider=provider, seconds=usage.get("seconds"),
             cost_usd=usage.get("cost"), generation_id=resp.headers.get("x-generation-id"))
    return payload


async def hear_a_silence() -> None:
    """One second of silence, sent once: any answer says that somebody transcribes for us.

    It takes the road of a video's sound, to the providers a video may end up with, and
    raises like a transcription does, but for lack of room: whoever says so is there.
    """
    settings = get_settings()
    with tempfile.NamedTemporaryFile(suffix=".wav") as sound:
        with wave.open(sound, "wb") as silence:
            silence.setnchannels(1)
            silence.setsampwidth(2)
            silence.setframerate(asr_chunks.SAMPLE_RATE)
            silence.writeframes(bytes(2 * asr_chunks.SAMPLE_RATE))
        sound.flush()
        audio_path = await _extract_audio(sound.name, settings.ffmpeg_bin)
    try:
        with suppress(NoRoom):
            await _ask_openrouter(
                audio_path, settings, None, list(dict.fromkeys(STT_PROVIDER_TRIES)))
    finally:
        os.remove(audio_path)


async def _transcribe_openrouter(
    audio_path: str, settings: object, language: str | None = None,
    opening: bool = True, provider: str = STT_PROVIDER_TRIES[0],
) -> Transcript:
    payload = await when_there_is_room(
        lambda: _ask_openrouter(audio_path, settings, language, [provider])
    )
    if provider != STT_PROVIDER_TRIES[0]:
        log.warning("transcribe.last_resort_provider", provider=provider,
                    first_choice=STT_PROVIDER_TRIES[0])
    returned = whisper_language(payload.get("language"))
    if language and returned and returned != language:
        log.warning("transcribe.language_mismatch", requested=language, returned=returned)
    raw_words = payload.get("words")
    if not raw_words and isinstance(payload.get("segments"), list):
        raw_words = [w for s in payload["segments"] for w in (s.get("words") or [])]
    if not raw_words:
        text = payload.get("text")
        if text is not None and not text.strip():
            raise NoSpeechError
        raise RuntimeError("openrouter_transcription_no_word_timestamps")
    return build_transcript(text=payload.get("text") or "", raw_words=raw_words,
                            raw_segments=payload.get("segments"),
                            language=payload.get("language"), backend="openrouter",
                            opening=opening)


def _is_transient(exc: Exception) -> bool:
    if isinstance(exc, TranscriptionHTTPError):
        # 400 too: on the first full run of an 83-minute source (2026-12-22) one
        # chunk was refused with a 400 after 13 s, and the identical request
        # went through a minute later. 404: the provider asked no longer serves
        # the model, the last try asks another one.
        return exc.status_code in {400, 404, 408, 429} or exc.status_code >= 500
    return isinstance(exc, httpx.TransportError)


async def _cuts(
    audio_path: str, duration: float, workdir: str, memory: JobMemory | None,
) -> list[asr_chunks.Cut]:
    """Where the attempt before cut: its pieces are paid for, and fit these cuts only."""
    kept = memory.read("asr_cuts") if memory else None
    try:
        if kept and abs(kept["duration"] - duration) <= SAME_VIDEO_SECONDS:
            return [asr_chunks.Cut(**cut) for cut in kept["cuts"]]
    except (KeyError, TypeError):
        pass  # another version wrote it: measured again
    cuts = await asr_chunks.plan_cuts(audio_path, duration, workdir)
    if memory:
        memory.write("asr_cuts", {"duration": duration, "cuts": [asdict(cut) for cut in cuts]})
    return cuts


async def _transcribe_long(
    audio_path: str, duration: float, language: str | None,
    request: Callable[[str, str | None, bool], Awaitable[Transcript]],
    memory: JobMemory | None = None,
) -> Transcript:
    """Transcribe a long source chunk by chunk and rejoin it (see asr_chunks).

    ``request(path, language, opening)`` transcribes one file. Without a hint,
    the language heard in the first chunk that has speech is pinned for the
    others. A chunk without speech (music, a break in a live) is an empty part.
    A chunk that fails for good fails the source: a transcript with a 25-minute
    hole would silently cost the client those minutes. The others stay in the
    ``memory`` of the video, and the next attempt only pays for what is missing.
    """
    with tempfile.TemporaryDirectory(prefix="cf_asr_") as workdir:
        cuts = await _cuts(audio_path, duration, workdir, memory)
        chunks = asr_chunks.chunks_for(cuts, duration)
        edges = [f"{cut.at:.3f}" for cut in cuts]
        log.info("transcribe.chunked", chunks=len(chunks), duration_seconds=round(duration, 1),
                 cuts=[asdict(cut) for cut in cuts])
        merged = spoken = None
        for index, chunk in enumerate(chunks):
            name = "asr_{}_{}".format(*["start", *edges, "end"][index:index + 2])
            # Whisper invents its captions where nobody speaks: at the source's
            # own start, and at a chunk's start when the previous chunk heard
            # nobody in their common seconds.
            opening = merged is None or not merged.words or (
                merged.words[-1].end <= chunk.start)
            seconds = chunk.end - chunk.start
            part = memory.read_transcript(seconds, name) if memory else None
            if part is None:
                path = os.path.join(workdir, f"chunk_{index}.mp3")
                await asr_chunks.extract_chunk(audio_path, chunk, path)
                try:
                    part = await request(path, language, opening)
                except NoSpeechError:
                    log.warning("transcribe.chunk_without_speech", chunk=index)
                    part = Transcript(text="", words=[])
                os.remove(path)
                if memory:
                    memory.write_transcript(part, seconds, name)
            if part.words:
                spoken = part
                language = language or whisper_language(part.language)
            part = asr_chunks.shifted(part, chunk.start)
            if merged is None:
                merged = part
                continue
            merged, joint = asr_chunks.join(merged, part, cuts[index - 1].at)
            log.info("transcribe.joint", **asdict(joint))
    if merged is None or spoken is None:
        raise NoSpeechError
    # Two passes can disagree by a few ms on the words either side of a joint.
    words, _ = repair_word_clock(merged.words)
    merged.words = repair_zero_duration_words(words)
    merged.language, merged.asr_backend = language or spoken.language, spoken.asr_backend
    log.info("transcribe.rejoined", chunks=len(chunks), words=len(merged.words),
             sentences=len(merged.sentences), language=merged.language)
    return merged


async def _transcribe_hosted(
    audio_path: str, language: str | None,
    request: Callable[[str, str | None, bool, int], Awaitable[Transcript]],
    memory: JobMemory | None = None,
) -> Transcript:
    """One request up to 30 minutes, chunks above (hosted ASRs cap uploads).

    Every request survives two transient failures: one 503 must neither fail a
    client's job nor throw away the chunks already paid for. ``request`` gets the
    number of the try last (0, 1, 2).
    """
    async def patient(path: str, lang: str | None, opening: bool) -> Transcript:
        for attempt, wait in enumerate(RETRY_WAITS_SECONDS):
            try:
                return await request(path, lang, opening, attempt)
            except Exception as exc:
                if not _is_transient(exc):
                    raise
                log.warning("transcribe.retry", wait_seconds=wait, err=str(exc)[:200],
                            error_type=type(exc).__name__)
            await asyncio.sleep(wait)
        return await request(path, lang, opening, len(RETRY_WAITS_SECONDS))

    hint, language = language, whisper_language(language)
    if hint and not language:
        log.warning("transcribe.language_hint_ignored", hint=hint)
    duration = 0.0
    if os.path.getsize(audio_path) > asr_chunks.SINGLE_PASS_SECONDS * AUDIO_BYTES_PER_SECOND:
        duration = await probe_duration_seconds(audio_path)
    if duration > asr_chunks.SINGLE_PASS_SECONDS:
        return await _transcribe_long(audio_path, duration, language, patient, memory)
    return await patient(audio_path, language, True)


async def transcribe(
    audio_or_video_path: str, *, trace_ctx: JobContext | None = None,
    language: str | None = None, memory: JobMemory | None = None,
) -> Transcript:
    settings = get_settings()
    audio_path = await _extract_audio(audio_or_video_path, settings.ffmpeg_bin)
    if trace_ctx is not None or language:
        log.info("transcribe.language_hint", language=language)

    async def observed(backend, model, call, *, fallback=False):
        metadata = {
            "step": "transcribe", "operation": "transcribe", "provider": backend,
            "requested_model": model, "fallback": fallback,
        }
        try:
            result = await call()
        except (Exception, asyncio.CancelledError) as exc:
            if trace_ctx is not None:
                record_call(trace_ctx, "transcription", **metadata,
                            status="canceled" if isinstance(exc, asyncio.CancelledError)
                            else "failed",
                            model=None, model_source=None, error_type=type(exc).__name__)
            raise
        if trace_ctx is not None:
            record_call(trace_ctx, "transcription", **metadata, status="succeeded",
                        model=model, model_source="request")
        return result

    def can_fall_back(backend: str, exc: Exception) -> bool:
        """The whisper-1 fallback needs both the switch and an OpenAI key."""
        if not settings.asr_fallback_to_openai:
            return False
        if not getattr(settings, "openai_api_key", ""):
            log.warning("transcribe.fallback_unavailable", backend=backend,
                        error_type=type(exc).__name__, reason="no_openai_api_key")
            return False
        log.warning(f"transcribe.{backend}_failed", error_type=type(exc).__name__)
        return True

    fallback = False
    try:
        if settings.asr_backend == "openrouter":
            try:
                return await observed(
                    "openrouter", settings.openrouter_transcribe_model,
                    lambda: _transcribe_hosted(
                        audio_path, language,
                        lambda path, lang, opening, attempt: _transcribe_openrouter(
                            path, settings, lang, opening, STT_PROVIDER_TRIES[attempt]),
                        memory,
                    ),
                )
            except NoSpeechError:
                raise  # an answer, not a failure: whisper-1 would bill the same silence
            except Exception as exc:
                if not can_fall_back("openrouter", exc):
                    raise
                fallback = True
        if settings.asr_backend == "mlx_whisper":
            try:
                from .asr_mlx import transcribe_mlx
                return await observed(
                    "mlx_whisper", settings.mlx_whisper_model,
                    lambda: transcribe_mlx(audio_path, settings.mlx_whisper_model),
                )
            except Exception as exc:
                if not can_fall_back("mlx", exc):
                    raise
                fallback = True
        return await observed(
            "openai", settings.openai_transcribe_model,
            lambda: _transcribe_hosted(
                audio_path, language,
                lambda path, lang, opening, _attempt: _transcribe_openai(
                    path, settings, lang, opening),
                memory,
            ), fallback=fallback,
        )
    finally:
        try:
            os.remove(audio_path)
        except OSError:
            pass


def transcript_to_timestamped_lines(t: Transcript, line_seconds: float = 12.0) -> str:
    """Compact representation used in the candidate prompt.

    We chunk the transcript words into ~12 second lines so the LLM gets explicit
    timestamps without exploding the token budget.
    """
    if not t.words:
        return f"[0.0] {t.text.strip()}"

    lines: list[str] = []
    bucket: list[str] = []
    bucket_start = t.words[0].start
    for w in t.words:
        if w.start - bucket_start >= line_seconds:
            lines.append(f"[{bucket_start:.1f}] {' '.join(bucket).strip()}")
            bucket = []
            bucket_start = w.start
        bucket.append(w.word)
    if bucket:
        lines.append(f"[{bucket_start:.1f}] {' '.join(bucket).strip()}")
    return "\n".join(lines)


def words_in_window(t: Transcript, start: float, end: float) -> list[TranscriptWord]:
    return [w for w in t.words if w.end >= start and w.start <= end]
