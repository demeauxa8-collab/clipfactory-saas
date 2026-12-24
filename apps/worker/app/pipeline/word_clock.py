"""When each word is really said: the clock every cut of the editor rests on.

A transcription knows the words of an episode, and their times far less well: it counts a pause
inside a word, starts a word where the one before it "ends", and now and then puts a word on the
wrong side of a silence. A cut made there eats a syllable, or keeps a piece of the next word.

So the sound is heard again, by the two speech models built into macOS (native/wordmap). They
know the words less well and the times better, and they are not wrong at the same places. Each
hearing is lined up on the words of the transcript; each word then takes, among the times it was
heard at, the one that suits the sound best: on a voice and not on a silence, as long as such a
word lasts, after the word before it, and with no voice left unexplained between the two.

The words, their number and their text never change. Nothing is paid, nothing is downloaded, and
no video is lost here: without the tool, without the language or without a readable sound, the
words get the best times that can be had with what is left, and the log says what was missing.
"""

from __future__ import annotations

import asyncio
import json
import re
import unicodedata
from bisect import bisect_left, bisect_right
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import replace
from functools import lru_cache
from itertools import accumulate, pairwise
from pathlib import Path
from typing import NamedTuple

import structlog

from ..models import Transcript, TranscriptSentence
from ..settings import get_settings
from .ffmpeg import FFmpegError, _run
from .job_memory import SAME_VIDEO_SECONDS, JobMemory
from .sound_marks import decode_sound, envelope_of
from .v4.loudness import SOLID_PAUSE, STEP, Loudness, spoken_seconds

log = structlog.get_logger(__name__)


class Word(NamedTuple):
    """A word as somebody heard it, in seconds."""

    text: str
    start: float
    end: float


class Time(NamedTuple):
    """A time a word may be given, and what it costs to believe it."""

    start: float
    end: float
    doubt: float


# --- the words of a hearing, lined up on those of the transcript ------------------

_ALONE = 0.62  # what a word costs when only one of the two heard it; a pair costs less than two
_REACH = 3.5  # seconds: no clock seen so far is further off than this
_DRIFT = 0.06  # what each second between the two times of a pair costs
_SAID = re.compile(r"\d+|[^\W\d_]+|[%€$£¥]")  # "70%," is "70" and "%": a sign is said aloud


class _Part(NamedTuple):
    """A piece of a word: "c'est" is two of them. Ears do not agree on what is one word."""

    text: str
    start: float
    end: float
    word: int  # the place of the word it belongs to


def _parts(words: Iterable[Word]) -> list[_Part]:
    """What is said in each word, without case nor accents, each part with its share of the time."""
    out = []
    for place, (text, start, end) in enumerate(words):
        letters = unicodedata.normalize("NFKD", text.casefold())
        said = _SAID.findall("".join(c for c in letters if not unicodedata.combining(c)))
        usual = [spoken_seconds(part) for part in said]
        pace = (end - start) / sum(usual) if said else 0
        for part, seconds in zip(said, usual, strict=True):
            out.append(_Part(part, start, start + seconds * pace, place))
            start += seconds * pace
    return out


@lru_cache(maxsize=1 << 16)
def _difference(a: str, b: str) -> float:
    """0 for the same letters, up to 1 when nothing is alike: the share of them to change."""
    if a == b:
        return 0.0
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        corner, row[0] = row[0], i
        for j, y in enumerate(b, 1):
            corner, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, corner + (x != y))
    return 0.25 + 0.75 * row[-1] / max(len(a), len(b))


def _line_up(ours: Sequence[_Part], theirs: Sequence[_Part]) -> list[tuple[int, int]]:
    """The parts both heard, in order: the cheapest way to go through the two lists together.

    ``costs[j - first]`` is the price of having gone through our parts so far and ``j`` of theirs.
    Only parts said within ``_REACH`` of each other are compared.
    """
    starts = [part.start for part in theirs]
    ours_alone, theirs_alone, pair = 0, 1, 2
    costs, first, rows = [0.0], 0, [(0, bytearray([theirs_alone]))]
    for mine in ours:
        low = max(first, bisect_left(starts, mine.start - _REACH))
        high = max(low, bisect_right(starts, mine.end + _REACH))
        while len(costs) <= high - first:
            costs.append(costs[-1] + _ALONE)
            rows[-1][1].append(theirs_alone)
        row, steps, middle = [], bytearray(), (mine.start + mine.end) / 2
        for j in range(low, high + 1):
            best, step = costs[j - first] + _ALONE, ours_alone
            if j > low and row[-1] + _ALONE < best:
                best, step = row[-1] + _ALONE, theirs_alone
            if j > first:
                other = theirs[j - 1]
                apart = abs(middle - (other.start + other.end) / 2)
                price = costs[j - 1 - first] + _DRIFT * apart
                if price < best and (price := price + _difference(mine.text, other.text)) < best:
                    best, step = price, pair
            row.append(best)
            steps.append(step)
        costs, first = row, low
        rows.append((low, steps))
    left = len(theirs) - first
    j = first + min(range(len(costs)), key=lambda k: costs[k] + _ALONE * (left - k))
    pairs, i = [], len(ours)
    while i > 0:
        low, steps = rows[i]
        step = steps[j - low]
        if step == pair:
            pairs.append((i - 1, j - 1))
        i -= step != theirs_alone
        j -= step != ours_alone
    return pairs[::-1]


def _recognised(words: Sequence[Word], heard: Sequence[Word], doubt: float) -> dict[int, Time]:
    """When another ear heard each word. One it only understood in part has no time here."""
    ours, theirs = _parts(words), _parts(heard)
    pairs: dict[int, list[tuple[_Part, _Part]]] = {}
    for i, j in _line_up(ours, theirs):
        pairs.setdefault(ours[i].word, []).append((ours[i], theirs[j]))
    whole, out = Counter(part.word for part in ours), {}
    for word, found in pairs.items():
        if len(found) == whole[word]:
            otherwise = max(_difference(mine.text, other.text) for mine, other in found)
            start, end = found[0][1].start, found[-1][1].end
            out[word] = Time(start, end, doubt + _OTHERWISE * otherwise)
    return out


# --- the time that suits the sound best -------------------------------------------

_SHORTEST_WORD = 0.04  # seconds
# What a doubtful time costs, in the same unit: seconds, more or less, that sound wrong.
_OTHERWISE = 0.3  # the ear understood another word there
_ONE_SIDE = 0.03  # the word is on one side only of a pause it was stretched over
_MISFIT = 1.6  # per second a word is too long, or too short, for its letters
_SILENT = 1.0  # per second of silence inside a word
_UNEXPLAINED = 1.2  # per second of voice between two words: somebody is saying something there
_SHARED = 3.0  # per second given to two words at once
_BACKWARDS = 5.0  # a word before the one it follows


class _Voice:
    """Where a voice is heard, every 10 ms."""

    def __init__(self, loud: Loudness) -> None:
        self._loud = loud
        self._heard = [value >= loud.threshold for value in loud.data]
        self._so_far = [0, *accumulate(self._heard)]

    def _place(self, t: float) -> int:
        return max(0, min(len(self._heard), round(t / STEP)))

    def seconds(self, start: float, end: float) -> float:
        a, b = self._place(start), self._place(end)
        return (self._so_far[b] - self._so_far[a]) * STEP if b > a else 0.0

    def within(self, start: float, end: float) -> tuple[float, float]:
        """The same stretch without the silence at its two ends."""
        a, b, least = self._place(start), self._place(end), round(_SHORTEST_WORD / STEP)
        if b == len(self._heard):  # the sound stops before the words do: nothing is known there
            return start, end
        while b - a > least and not self._heard[a]:
            a += 1
        while b - a > least and not self._heard[b - 1]:
            b -= 1
        return a * STEP, max(b, a + least) * STEP

    def sides(self, start: float, end: float) -> list[tuple[float, float]]:
        """What is on each side of the pauses of a word: it was said on one of them only."""
        pauses = [p for p in self._loud.silences(start, end) if p[1] - p[0] >= SOLID_PAUSE - 1e-9]
        if not pauses:
            return []
        edges = [start, *(t for pause in pauses for t in pause), end]
        spans = zip(edges[::2], edges[1::2], strict=True)
        return [(a, b) for a, b in spans if b - a > _SHORTEST_WORD]


def _weigh(word: str, heard: Iterable[Time], voice: _Voice) -> list[Time]:
    """The times a word may take, set on the voice; the doubt says how badly each one suits it."""
    doubts: dict[tuple[float, float], float] = {}
    for start, end, doubt in heard:
        spans = [(start, end, doubt)]
        spans += [(a, b, doubt + _ONE_SIDE) for a, b in voice.sides(start, end)]
        for a, b, price in spans:
            span = voice.within(a, b)
            doubts[span] = min(price, doubts.get(span, price))
    usual, out = spoken_seconds(word), []
    for (start, end), doubt in doubts.items():
        lasts = end - start
        doubt += _MISFIT * max(0.0, lasts - 1.5 * usual, 0.45 * usual - lasts)
        doubt += _SILENT * (lasts - voice.seconds(start, end))
        out.append(Time(start, end, doubt))
    return out


def _follow(times: Sequence[Sequence[Time]], voice: _Voice) -> list[Time]:
    """One time per word, so that the whole episode is as little doubtful as it can be."""
    costs, ways = [time.doubt for time in times[0]], []
    for before, now in pairwise(times):
        row, way = [], []
        for time in now:
            best, chosen = float("inf"), 0
            for k, last in enumerate(before):
                price = costs[k]
                if price >= best:
                    continue
                price += _SHARED * max(0.0, last.end - time.start)
                price += _UNEXPLAINED * voice.seconds(last.end, time.start)
                if time.start < last.start + 0.02 or time.end < last.end - 0.02:
                    price += _BACKWARDS
                if price < best:
                    best, chosen = price, k
            row.append(best + time.doubt)
            way.append(chosen)
        costs = row
        ways.append(way)
    k = costs.index(min(costs))
    chosen_times = [times[-1][k]]
    for before, way in zip(reversed(times[:-1]), reversed(ways), strict=True):
        k = way[k]
        chosen_times.append(before[k])
    return chosen_times[::-1]


def _apart(times: Sequence[Time]) -> list[tuple[float, float]]:
    """Nobody says two words at once: what two of them share is cut in the middle."""
    out: list[tuple[float, float]] = []
    for start, end, _ in times:
        if out and start < out[-1][1]:
            begins = out[-1][0]
            middle = max(begins + 0.03, (start + out[-1][1]) / 2)
            out[-1] = (begins, middle)
            start, end = middle, max(end, middle + 0.03)
        out.append((start, end))
    return out


def set_times(
    words: Sequence[Word], hearings: Mapping[str, dict[int, Time]], loud: Loudness
) -> list[tuple[float, float]]:
    """The best start and end of every word, among the times it was heard at."""
    voice, times = _Voice(loud), []
    for i, word in enumerate(words):
        heard = [Time(word.start, word.end, _OWN_DOUBT)]
        heard += [hearing[i] for hearing in hearings.values() if i in hearing]
        times.append(_weigh(word.text, heard, voice))
    return _apart(_follow(times, voice))


# --- the two ears of macOS --------------------------------------------------------

# What it costs to believe each of them: dictation places the words best.
_EARS = {"dictation": 0.0, "transcriber": 0.07}
_OWN_DOUBT = 0.03  # the time the transcription gave is one more to choose from
_ENOUGH = 0.5  # of the words are the same, or another video or another language was heard
_PATIENCE = (60, 0.15)  # seconds to wait, and as many more for each second of sound


class _Unheard(Exception):
    """Why an ear is of no use for this video."""


async def _hear(
    model: str, sound: str, language: str, seconds: float, memory: JobMemory
) -> list[Word]:
    """What one of the models of macOS hears, or heard the last time this folder was used."""
    name = f"heard_{model}_{language}"
    kept = memory.read(name)
    if not kept or abs(kept["seconds"] - seconds) > SAME_VIDEO_SECONDS:
        code, answer, errors = await _run(
            [get_settings().wordmap_bin, "--language", language, "--model", model, sound],
            timeout_seconds=_PATIENCE[0] + _PATIENCE[1] * seconds, what="word map",
        )
        if code:
            raise _Unheard(errors.strip()[-200:] or f"exit {code}")
        kept = {"seconds": seconds, **json.loads(answer)}
        memory.write(name, kept)
    return _whole(Word(p["text"], p["start"], p["end"]) for p in kept["pieces"])


def _whole(pieces: Iterable[Word]) -> list[Word]:
    """macOS may cut a number in two, "5" then "00": one word again."""
    out: list[Word] = []
    for piece in pieces:
        if out and out[-1].text[-1:].isalnum() and piece.text[:1].isalnum():
            piece = Word(out[-1].text + piece.text, out[-1].start, piece.end)
            out.pop()
        out.append(piece)
    return out


async def _listen(
    sound: str, words: Sequence[Word], language: str | None, seconds: float, memory: JobMemory
) -> tuple[dict[str, dict[int, Time]], dict[str, str]]:
    """When each ear heard each word, and why an ear is missing.

    One after the other: they share one chip, and together they take longer.
    """
    hearings, missing = {}, {}
    for model, doubt in _EARS.items():
        try:
            if not language:
                raise _Unheard("the transcription does not say the language")
            heard = await _hear(model, sound, language, seconds, memory)
            hearing = await asyncio.to_thread(_recognised, words, heard, doubt)
            same = sum(time.doubt == doubt for time in hearing.values())
            if same < _ENOUGH * len(words):
                raise _Unheard(f"only {same} of {len(words)} words are the same")
            hearings[model] = hearing
        except (_Unheard, FFmpegError, ValueError, KeyError, TypeError) as exc:
            missing[model] = str(exc)[:200] or type(exc).__name__
    return hearings, missing


async def true_clock(source: str, transcript: Transcript, *, workdir: str) -> Transcript:
    """The same words, each at the time it is really said.

    What the machine hears is kept in ``workdir``: a second call does not listen again. Whatever
    fails, words come back with the best times that can be had without it.
    """
    if not transcript.words:
        return transcript
    words = [Word(word.word, word.start, word.end) for word in transcript.words]
    sound = None
    try:
        Path(workdir).mkdir(parents=True, exist_ok=True)
        sound = await decode_sound(source, workdir)
        loud = Loudness(await asyncio.to_thread(envelope_of, sound))
        hearings, missing = await _listen(
            sound, words, transcript.language, len(loud.data) * STEP, JobMemory(Path(workdir))
        )
        times = await asyncio.to_thread(set_times, words, hearings, loud)
    except Exception as exc:  # a clock that cannot be set never costs a video
        log.warning("word_clock.not_set", reason=str(exc)[:200] or type(exc).__name__)
        return transcript
    finally:
        if sound:
            Path(sound).unlink(missing_ok=True)
    moved = sum(
        max(abs(start - word.start), abs(end - word.end)) > 0.15
        for word, (start, end) in zip(words, times, strict=True)
    )
    tell = log.info if hearings else log.warning
    tell("word_clock.set", words=len(words), moved=moved, heard=sorted(hearings), missing=missing)
    return replace(
        transcript,
        words=[
            replace(word, start=start, end=end)
            for word, (start, end) in zip(transcript.words, times, strict=True)
        ],
        sentences=_carried(transcript.sentences, words, times),
    )


def _carried(
    sentences: Sequence[TranscriptSentence],
    words: Sequence[Word],
    times: Sequence[tuple[float, float]],
) -> list[TranscriptSentence]:
    """Sentences move with the words they begin and end on: that is how each word finds its
    punctuation again (phrases.punctuation_marks)."""
    starts, out = [word.start for word in words], []
    for sentence in sentences:
        first = min(bisect_left(starts, sentence.start), len(words) - 1)
        last = max(first, bisect_left(starts, sentence.end) - 1)
        out.append(replace(
            sentence,
            start=sentence.start + times[first][0] - words[first].start,
            end=sentence.end + times[last][1] - words[last].end,
        ))
    return out
