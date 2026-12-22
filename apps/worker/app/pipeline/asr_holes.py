"""Hear again the phrases the ASR skipped.

whisper-large-v3 drops whole phrases inside a long file, in clean audio, and its
word clock shows a hole there. The same seconds sent alone come back. So each
hole of 1.5 s or more, when it is as loud as the speech around it, is sent on a
short window to two ASRs:

1. the transcript's own model, which spells the known words around the hole as
   before: it tells which words are new;
2. another one, which has to have heard the same. Its spelling and its clock go
   in: it gets names and endings right more often.

Over music, silence or another language the two write different things, and the
hole stays a hole. Known words, their clock and their order never change. Off by
default (``ASR_FILL_HOLES``).
"""

from __future__ import annotations

import asyncio
import difflib
import itertools
import os
import re
import tempfile
import time
import unicodedata
import wave
from array import array
from collections import Counter
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, replace

import structlog

from ..models import Transcript, TranscriptSentence, TranscriptWord
from ..settings import get_settings
from .asr_chunks import (
    FRAME_SECONDS,
    SAMPLE_RATE,
    _chars,
    _ends_sentence,
    align_words,
    frame_levels,
)
from .ffmpeg import FFmpegError, _run

log = structlog.get_logger()

MIN_HOLE_SECONDS = 1.5
# A longer one is a break or a music sequence, not a skipped phrase.
MAX_HOLE_SECONDS = 60.0
# Longest first. An 83-minute interview has 49; a stream full of pauses is not
# worth an hour of requests.
MAX_HOLES = 120
# Heard with the hole, so that both ASRs start on words already known.
CONTEXT_SECONDS = 1.0
# A hole holds speech when this share of it is less than this far below the
# level of its context.
MIN_LOUD_SHARE = 0.4
SPEECH_DROP_DB = 10.0
MAX_PARALLEL = 4
# Holes not heard by then stay holes.
STEP_SECONDS = 120.0

MIN_AGREEMENT = 0.7
# Letters in common of two spellings of the same words: "partir" / "parti".
SAME_WORDS = 0.65
# Known words in a row found inside the hole: no longer a coincidence.
ECHO_WORDS = 4
# One word alone adds little to a caption and is easily an echo of its neighbour.
MIN_WORDS = 2
MIN_WORD_SECONDS = 0.1
KNOWN_WORDS = 20
# large-v3 leaves hesitations out everywhere else.
_HESITATIONS = frozenset({"euh", "heu", "hum", "hmm", "mm", "mhm", "um", "uh", "uhm"})

Ear = Callable[[str], Awaitable[Sequence[TranscriptWord]]]


@dataclass(frozen=True)
class Hole:
    start: float
    end: float
    before: tuple[TranscriptWord, ...]  # the last known words, up to the hole
    after: tuple[TranscriptWord, ...]

    @property
    def heard_from(self) -> float:
        return max(0.0, self.start - CONTEXT_SECONDS)


def _spoken(words: Sequence[TranscriptWord]) -> list[TranscriptWord]:
    return [w for w in words if _chars(w.word) and _chars(w.word) not in _HESITATIONS]


def find_holes(words: Sequence[TranscriptWord]) -> list[Hole]:
    return [
        Hole(a.end, b.start, tuple(_spoken(words[max(0, i + 1 - KNOWN_WORDS):i + 1])),
             tuple(_spoken(words[i + 1:i + 1 + KNOWN_WORDS])))
        for i, (a, b) in enumerate(itertools.pairwise(words))
        if MIN_HOLE_SECONDS <= b.start - a.end <= MAX_HOLE_SECONDS
    ]


# --- which words are new ----------------------------------------------------


@dataclass(frozen=True)
class _Span:
    """The heard words that lie between the known words around a hole."""

    first: int
    last: int
    # The known word next to the hole was heard there, letter for letter.
    sure_first: bool
    sure_last: bool


def _alike(a: Sequence[TranscriptWord], b: Sequence[TranscriptWord]) -> float:
    """Share of letters in common, 0 when they hold different numbers."""
    said = [
        "".join(c for c in unicodedata.normalize("NFKD", "".join(_chars(w.word) for w in words))
                if not unicodedata.combining(c))
        for words in (a, b)
    ]
    if re.findall(r"\d", said[0]) != re.findall(r"\d", said[1]):
        return 0.0
    return difflib.SequenceMatcher(None, *said, autojunk=False).ratio()


def _between(heard: Sequence[TranscriptWord], hole: Hole) -> _Span:
    """The text tells where the hole starts and ends when the known word next to it
    was heard again: two passes put a word beside a hole up to half a second
    apart. The clock decides otherwise.
    """
    before = [w for w in hole.before if w.end > hole.start - 2 * CONTEXT_SECONDS]
    after = [w for w in hole.after if w.start < hole.end + 2 * CONTEXT_SECONDS]
    pairs = dict(align_words([*before, *after], heard))
    first = max((j + 1 for i, j in pairs.items() if i < len(before)), default=0)
    last = min((j for i, j in pairs.items() if i >= len(before)), default=len(heard))
    sure_first, sure_last = len(before) - 1 in pairs, len(before) in pairs
    if not sure_first:
        first = next((j for j in range(first, last)
                      if heard[j].start + heard[j].end >= 2 * hole.start), last)
    if not sure_last:
        last = next((j + 1 for j in reversed(range(first, last))
                     if heard[j].start + heard[j].end <= 2 * hole.end), first)
    return _Span(first, last, sure_first, sure_last)


def _tokens(words: Sequence[TranscriptWord]) -> list[str]:
    """Split alike whatever the ASR: "c'est-à-dire" / "c 'est à dire"."""
    return re.findall(r"\w+", " ".join(w.word for w in words).casefold())


def _repeated(
    new: Sequence[TranscriptWord], known: Sequence[TranscriptWord], alike: float,
) -> int:
    """How many of the first new words say the last known ones again."""
    return next((n for n in range(min(len(new), len(known)), 0, -1)
                 if _alike(new[:n], known[-n:]) >= alike), 0)


def _misplaced(
    new: Sequence[TranscriptWord], heard: Sequence[TranscriptWord], hole: Hole,
) -> bool:
    """Are the known words beside the hole said inside it, and not beside it?

    The transcript has no hole there: its clock slipped. Its words would come
    twice.
    """
    for side in (hole.before, hole.after):
        run = difflib.SequenceMatcher(
            None, _tokens(side), _tokens(new), autojunk=False).find_longest_match().size
        beside = [w for w in side if w.end > hole.start - CONTEXT_SECONDS
                  and w.start < hole.end + CONTEXT_SECONDS]
        if run >= ECHO_WORDS and 2 * len(align_words(beside, heard)) < len(beside):
            return True
    return False


def _fit(words: Sequence[TranscriptWord], hole: Hole) -> list[TranscriptWord]:
    """In order inside the hole; words another clock puts past its end share it."""
    least = min(MIN_WORD_SECONDS, (hole.end - hole.start) / max(1, len(words)))
    fitted: list[TranscriptWord] = []
    at = hole.start
    for left, word in zip(range(len(words), 0, -1), words, strict=True):
        start = min(max(word.start, at), hole.end - left * least)
        at = max(start + least, min(word.end, hole.end - (left - 1) * least))
        fitted.append(replace(word, start=start, end=at))
    return fitted


def recovered(
    again: Sequence[TranscriptWord], other: Sequence[TranscriptWord], hole: Hole,
) -> list[TranscriptWord]:
    """The words said in the hole, as the other ASR spells them; none in doubt.

    ``again`` is the transcript's own ASR on the window alone.
    """
    again, other = _spoken(again), _spoken(other)
    new, mine = _between(again, hole), _between(other, hole)
    pairs = align_words(again, other)
    common = [(i, j) for i, j in pairs if new.first <= i < new.last]
    if not common:
        return []
    # Where the other ASR did not hear the known word as it is written, it gets
    # as many words at that edge as this one has there.
    (i, j), (k, m) = common[0], common[-1]
    low = mine.first if mine.sure_first else max(
        [0, j - (i - new.first), *(b + 1 for a, b in pairs if a < new.first)])
    high = mine.last if mine.sure_last else min(
        [len(other), m + new.last - k, *(b for a, b in pairs if a >= new.last)])
    shared, said = {j for _, j in common}, [_chars(w.word) for w in other]
    # large-v3 writes "le" where the other one writes "le le le".
    words = [other[j] for j in range(low, high)
             if j in shared or said[j] not in {*said[max(0, j - 1):j], *said[j + 1:j + 2]}]
    agreement = difflib.SequenceMatcher(
        None, _tokens(words), _tokens(again[new.first:new.last]), autojunk=False).ratio()
    if agreement < MIN_AGREEMENT or _misplaced(words, again, hole):
        return []
    words = words[_repeated(words, hole.before, 1.0 if mine.sure_first else SAME_WORDS):]
    echo = _repeated(words[::-1], hole.after[::-1], 1.0 if mine.sure_last else SAME_WORDS)
    words = words[:len(words) - echo]
    return _fit(words, hole) if len(words) >= MIN_WORDS else []


# --- into the transcript ----------------------------------------------------


def _sentence(words: Sequence[TranscriptWord]) -> TranscriptSentence:
    return TranscriptSentence(start=words[0].start, end=words[-1].end,
                              text=" ".join(w.word for w in words))


def _fused(a: TranscriptSentence, b: TranscriptSentence) -> TranscriptSentence:
    return TranscriptSentence(start=a.start, end=b.end, text=f"{a.text} {b.text}")


def add_sentences(
    sentences: Sequence[TranscriptSentence], words: Sequence[TranscriptWord], hole: Hole,
) -> list[TranscriptSentence]:
    """Sentences for the recovered words: captions break and clips end on them.

    A piece that does not end a sentence joins the one it runs into: two halves
    would read as a sentence end.
    """
    if not sentences or any(s.start < hole.start and s.end > hole.end for s in sentences):
        return list(sentences)
    left = [s for s in sentences if s.start < hole.start]
    right = [s for s in sentences if s.start >= hole.start]
    ends = [i + 1 for i, w in enumerate(words) if _ends_sentence(w.word)]
    edges = sorted({0, *ends, len(words)})
    new = [_sentence(words[a:b]) for a, b in itertools.pairwise(edges)]
    if right:
        if _ends_sentence(words[-1].word):
            right[0] = replace(right[0], start=max(right[0].start, words[-1].end))
        else:
            new[-1] = _fused(new[-1], right.pop(0))
    if left:
        if _ends_sentence(left[-1].text):
            left[-1] = replace(left[-1], end=min(left[-1].end, words[0].start))
        else:
            new[0] = _fused(left.pop(), new[0])
    return [*left, *new, *right]


# --- hearing ----------------------------------------------------------------


def _is_loud(samples: bytes, hole: Hole) -> bool:
    levels = frame_levels(array("h", samples))
    first, last = (round((at - hole.heard_from) / FRAME_SECONDS)
                   for at in (hole.start, hole.end))
    inside, around = levels[first:last], sorted([*levels[:first], *levels[last:]])
    if not inside or not around:
        return False
    speech = around[len(around) // 2]
    return sum(x > speech - SPEECH_DROP_DB for x in inside) >= MIN_LOUD_SHARE * len(inside)


def _loud_windows(pcm: str, holes: Sequence[Hole], workdir: str) -> list[tuple[Hole, str]]:
    """The holes that may hold speech, each with its seconds in a WAV file."""
    windows = []
    with open(pcm, "rb") as audio:
        for index, hole in enumerate(holes):
            seconds = hole.end + CONTEXT_SECONDS - hole.heard_from
            audio.seek(2 * round(hole.heard_from * SAMPLE_RATE))
            samples = audio.read(2 * round(seconds * SAMPLE_RATE))
            if not _is_loud(samples, hole):
                continue
            path = os.path.join(workdir, f"{index}.wav")
            with wave.open(path, "wb") as wav:
                wav.setnchannels(1)
                wav.setsampwidth(2)
                wav.setframerate(SAMPLE_RATE)
                wav.writeframes(samples)
            windows.append((hole, path))
    return windows


async def _hear(path: str, hole: Hole, again: Ear, other: Ear) -> list[TranscriptWord]:
    async def heard(ear: Ear) -> list[TranscriptWord]:
        return [replace(w, start=w.start + hole.heard_from, end=w.end + hole.heard_from)
                for w in _spoken(await ear(path))]

    first = await heard(again)
    span = _between(first, hole)
    if span.last - span.first < MIN_WORDS:
        return []  # nothing for the second one to confirm
    return recovered(first, await heard(other), hole)


async def fill_holes(
    transcript: Transcript, audio_path: str, again: Ear, other: Ear,
) -> Transcript:
    """The transcript with the phrases its ASR skipped.

    ``again`` and ``other`` transcribe one short file: the transcript's own model,
    then the one that has to agree. A hole whose requests fail stays a hole.
    """
    started = time.monotonic()
    holes = find_holes(transcript.words)
    if not holes:
        return transcript
    longest = sorted(holes, key=lambda h: h.start - h.end)[:MAX_HOLES]
    slots = asyncio.Semaphore(MAX_PARALLEL)

    async def hear(hole: Hole, path: str) -> list[TranscriptWord]:
        async with slots:
            return await _hear(path, hole, again, other)

    with tempfile.TemporaryDirectory(prefix="cf_holes_") as workdir:
        # Decoded whole, then cut on samples: a seek in an MP3 is not exact.
        pcm = os.path.join(workdir, "audio.s16")
        code, _, err = await _run([
            get_settings().ffmpeg_bin, "-hide_banner", "-loglevel", "error", "-y",
            "-i", audio_path, "-ac", "1", "-ar", str(SAMPLE_RATE), "-f", "s16le", pcm,
        ])
        if code != 0:
            raise FFmpegError(f"asr holes extraction failed: {err.strip()[-300:]}")
        windows = await asyncio.to_thread(_loud_windows, pcm, longest, workdir)
        os.remove(pcm)
        tasks = [asyncio.create_task(hear(hole, path)) for hole, path in windows]
        try:
            if tasks:
                await asyncio.wait(tasks, timeout=STEP_SECONDS)
        finally:
            for task in tasks:
                task.cancel()
            results = await asyncio.gather(*tasks, return_exceptions=True)

    found = [(hole, words) for (hole, _), words in zip(windows, results, strict=True)
             if isinstance(words, list) and words]
    errors = Counter(type(r).__name__ for r in results if isinstance(r, BaseException))
    (log.warning if errors else log.info)(
        "transcribe.holes", holes=len(holes), heard=len(windows), filled=len(found),
        words=sum(len(words) for _, words in found),
        speech_seconds=round(sum(hole.end - hole.start for hole, _ in found), 1),
        errors=dict(errors), elapsed_seconds=round(time.monotonic() - started, 1))
    if not found:
        return transcript
    sentences = transcript.sentences
    for hole, words in found:
        sentences = add_sentences(sentences, words, hole)
    words = sorted([*transcript.words, *(w for _, new in found for w in new)],
                   key=lambda w: w.start)
    text = " ".join(s.text for s in sentences) or " ".join(w.word for w in words)
    return replace(transcript, text=text, words=words, sentences=sentences)
