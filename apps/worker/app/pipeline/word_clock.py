"""When each word is really said: the clock every cut of the editor rests on.

A transcription knows the words of an episode, and their times far less well: it counts a pause
inside a word, starts a word where the one before it "ends", and now and then puts a word on the
wrong side of a silence. A cut made there eats a syllable, or keeps a piece of the next word.

So the sound is heard again, by the two speech models built into macOS (native/wordmap). They
know the words less well and the times better, and they are not wrong at the same places. Each
hearing is lined up on the words of the transcript. Every ear then has its say on where each word
starts and where it ends, for what it is worth: how often it is wrong, and which way, has been
measured. The sound settles where a voice begins and stops.

The words, their number and their text never change. Nothing is paid, nothing is downloaded, and
no video is lost here: when macOS hears nothing (no tool, no model of the language, no readable
sound), the words keep the times of the transcription, and the log says why. Corrected with the
sound alone they would be no better: it was tried.
"""

from __future__ import annotations

import asyncio
import json
import math
import re
import unicodedata
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import replace
from functools import lru_cache
from itertools import pairwise, product
from pathlib import Path
from statistics import median
from typing import Any, NamedTuple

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


class _Unheard(Exception):
    """Why an ear is of no use for this video."""


# --- the words of a hearing, lined up on those of the transcript ------------------

_ALONE = 0.62  # what a word costs when only one of the two heard it; a pair costs less than two
_REACH = 3.5  # seconds: no clock seen so far is further off than this
_ENOUGH = 0.25  # of the words are the same: 0.45 in a noisy street, 0.08 with another video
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


def _recognised(words: Sequence[Word], heard: Sequence[Word]) -> dict[int, Word]:
    """What another ear heard for each word. One it only understood in part has no time here.

    Raises _Unheard when it hardly understood the same words."""
    ours, theirs = _parts(words), _parts(heard)
    whole, pairs = Counter(part.word for part in ours), defaultdict(list)
    for i, j in _line_up(ours, theirs):
        pairs[ours[i].word].append((ours[i].text, theirs[j]))
    out, same = {}, 0
    for word, found in pairs.items():
        if len(found) == whole[word]:
            text = " ".join(other.text for _, other in found)
            out[word] = Word(text, found[0][1].start, found[-1][1].end)
            same += all(mine == other.text for mine, other in found)
    if same < _ENOUGH * len(words):
        raise _Unheard(f"only {same} of {len(words)} words are the same")
    return out


# --- the times that suit best what every ear heard -------------------------------

_SHORTEST_WORD = 0.04  # seconds


class _Ear(NamedTuple):
    """How an ear goes wrong. What it costs to believe that it did is minus the logarithm of how
    often it does: 4 is one word in fifty-five, 6 one in four hundred. Counted on two episodes,
    29,000 words, where the two other ears agree against it."""

    late: float  # seconds it adds to the times of a word
    blur: float  # seconds it is usually wrong by, once those are taken away
    starts_early: float  # it counted the pause before the word, most of the time
    starts_late: float
    ends_early: float
    ends_late: float  # it counted the pause after the word
    elsewhere: float  # the word was not said there at all

    def doubts(self, heard: tuple[float, float], start: float, end: float) -> float:
        """What it costs to say from start to end, when this ear heard the word there."""
        first, last = heard[0] - start, heard[1] - end
        near_start, near_end = abs(first) / self.blur, abs(last) / self.blur
        return min(
            near_start + near_end,
            (self.starts_early if first < 0 else self.starts_late) + near_end,
            (self.ends_early if last < 0 else self.ends_late) + near_start,
            self.elsewhere,
        )


_TRANSCRIPTION = _Ear(0, 0.06, 4, 5.5, 5, 6, 6.5)  # how late it runs is read in each video
# The one that places the words best comes first.
_EARS = {
    "dictation": _Ear(0.015, 0.04, 5, 5.5, 6.5, 4, 6),
    "transcriber": _Ear(0.1, 0.1, 3.5, 6, 5, 4, 6.5),
}
_SAME_PLACE = 0.3  # seconds: two ears further apart did not hear the word at the same place
_AROUND = 100  # words before and after one, enough to know how late the transcription is there
_PAUSE = 5.0  # a pause inside a word: one in 150 of those all the ears agree on
_USUAL = 0.47  # what a word lasts in running speech, for one said on its own
_SPREAD = 0.47  # and how much that varies: the logarithm of its length is spread like this
_SHARED = 25.0  # per second given to two words at once
_BACKWARDS = 50.0  # a word before the one it follows: never


class _Voice:
    """Where a voice is heard, every 10 ms, and where it stops."""

    def __init__(self, loud: Loudness) -> None:
        self._heard = [value >= loud.threshold for value in loud.data]
        pauses = loud.silences(0, len(loud.data) * STEP)
        solid = [pause for pause in pauses if pause[1] - pause[0] >= SOLID_PAUSE - 1e-9]
        self._stops, self._starts = [a for a, _ in solid], [b for _, b in solid]

    def _place(self, t: float) -> int:
        return max(0, min(len(self._heard), round(t / STEP)))

    def within(self, start: float, end: float) -> tuple[float, float]:
        """The same stretch without the silence at its two ends."""
        a, b, least = self._place(start), self._place(end), round(_SHORTEST_WORD / STEP)
        if a + least > len(self._heard):  # the sound stops before this word: nothing is known
            return start, max(end, start + _SHORTEST_WORD)
        while b - a > least and not self._heard[a]:
            a += 1
        while b - a > least and not self._heard[b - 1]:
            b -= 1
        return a * STEP, max(b, a + least) * STEP

    def _pauses(self, start: float, end: float) -> range:
        return range(bisect_left(self._stops, start), bisect_right(self._starts, end))

    def pauses(self, start: float, end: float) -> int:
        return len(self._pauses(start, end))

    def edges(self, start: float, end: float) -> tuple[list[float], list[float]]:
        """Where a word heard there may start, and where it may end: when the ear counted a pause
        with it, the word was said before that pause or after it."""
        pauses = self._pauses(start, end)
        if not pauses:
            return [start], [end]
        return [start, self._starts[pauses[-1]]], [self._stops[pauses[0]], end]


def _unusual(word: str, seconds: float) -> float:
    """What it costs to believe that a word lasted this long."""
    apart = math.log(seconds / (_USUAL * spoken_seconds(word))) / _SPREAD
    return apart * apart / 2


def _choices(
    word: str, heard: Sequence[tuple[_Ear, float, float]], voice: _Voice
) -> list[Time]:
    """The times this word may take: any start with any end."""
    spans = [(ear, voice.within(start - ear.late, end - ear.late)) for ear, start, end in heard]
    starts, ends = set(), set()
    for _, span in spans:
        first, last = voice.edges(*span)
        starts.update(first)
        ends.update(last)
    out = []
    for start, end in product(sorted(starts), sorted(ends)):
        if end - start < _SHORTEST_WORD - 1e-9:
            continue
        doubt = sum(ear.doubts(span, start, end) for ear, span in spans)
        doubt += _unusual(word, end - start) + _PAUSE * voice.pauses(start, end)
        out.append(Time(start, end, doubt))
    return out


def _follow(choices: Sequence[Sequence[Time]]) -> list[Time]:
    """One time for each word, so that the whole episode is as little doubtful as it can be."""
    costs, ways = [time.doubt for time in choices[0]], []
    for before, now in pairwise(choices):
        row, way = [], []
        for time in now:
            prices = [
                cost
                + _SHARED * max(0.0, last.end - time.start)
                + _BACKWARDS * (time.start < last.start + 0.02 or time.end < last.end - 0.02)
                for cost, last in zip(costs, before, strict=True)
            ]
            best = min(prices)
            row.append(best + time.doubt)
            way.append(prices.index(best))
        costs = row
        ways.append(way)
    k = costs.index(min(costs))
    chosen = [choices[-1][k]]
    for before, way in zip(reversed(choices[:-1]), reversed(ways), strict=True):
        k = way[k]
        chosen.append(before[k])
    return chosen[::-1]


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


def _own_lateness(
    words: Sequence[Word], hearings: Mapping[str, Mapping[int, Word]]
) -> list[float]:
    """How late the transcription is around each word, against the best of the other ears.

    Theirs never changes. That of the transcription went from 0.12 s early to 0.03 s late on
    nine videos, and the chunks of a long one do not all come from the same provider."""
    for name, heard in hearings.items():
        apart = [
            (i, (words[i].start + words[i].end - said.start - said.end) / 2)
            for i, said in sorted(heard.items())
        ]
        known = [(i, late) for i, late in apart if abs(late) < _SAME_PLACE]
        if not known:
            continue
        lates, places = [late for _, late in known], (
            bisect_left(known, (i,)) for i in range(len(words)))
        return [
            _EARS[name].late + median(lates[max(0, k - _AROUND):k + _AROUND]) for k in places]
    return [_TRANSCRIPTION.late] * len(words)


def set_times(
    words: Sequence[Word], hearings: Mapping[str, Mapping[int, Word]], loud: Loudness
) -> list[tuple[float, float]]:
    """The best start and end of every word, among those the ears gave, the best ear first."""
    voice, choices = _Voice(loud), []
    for i, (word, late) in enumerate(zip(words, _own_lateness(words, hearings), strict=True)):
        heard = [(_TRANSCRIPTION._replace(late=late), word.start, word.end)]
        for name, hearing in hearings.items():
            if i in hearing:
                heard.append((_EARS[name], hearing[i].start, hearing[i].end))
        choices.append(_choices(word.text, heard, voice))
    return _apart(_follow(choices))


# --- the two ears of macOS --------------------------------------------------------

_PATIENCE = (60, 0.15)  # seconds to wait, and as many more for each second of sound


async def _hear(
    model: str, sound: str, language: str, seconds: float, memory: JobMemory
) -> list[Word]:
    """What one of the models of macOS hears, or heard the last time this folder was used."""
    name = f"heard_{model}"
    kept = memory.read(name)
    if kept is not None:
        try:
            same = abs(kept["seconds"] - seconds) <= SAME_VIDEO_SECONDS
            if same and kept["language"] == language:
                return _said(kept)
        except (_Unheard, KeyError, TypeError):
            log.warning("word_clock.memory_of_another_shape", name=name)  # it is heard again
    code, answer, errors = await _run(
        [get_settings().wordmap_bin, "--language", language, "--model", model, sound],
        timeout_seconds=_PATIENCE[0] + _PATIENCE[1] * seconds, what="word map",
    )
    if code:
        raise _Unheard(errors.strip()[-200:] or f"exit {code}")
    heard = json.loads(answer)
    words = _said(heard)
    memory.write(name, {"seconds": seconds, "language": language, "pieces": heard["pieces"]})
    return words


def _said(answer: Mapping[str, Any]) -> list[Word]:
    try:
        return _whole(
            Word(str(piece["text"]), float(piece["start"]), float(piece["end"]))
            for piece in answer["pieces"]
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise _Unheard(f"an answer of another shape: {type(exc).__name__} {exc}") from exc


def _whole(pieces: Iterable[Word]) -> list[Word]:
    """macOS may cut a number in two, "5" then "00": one word again."""
    out: list[Word] = []
    for piece in pieces:
        if out and out[-1].text[-1:].isdigit() and piece.text[:1].isdigit():
            piece = Word(out[-1].text + piece.text, out[-1].start, piece.end)
            out.pop()
        out.append(piece)
    return out


async def _listen(
    sound: str, words: Sequence[Word], language: str | None, seconds: float, memory: JobMemory
) -> tuple[dict[str, dict[int, Word]], dict[str, str]]:
    """What each ear heard for each word, and why an ear is missing.

    One after the other: they share one chip, and together they take longer.
    """
    hearings, missing = {}, {}
    for model in _EARS:
        try:
            if not language:
                raise _Unheard("the transcription does not say the language")
            heard = await _hear(model, sound, language, seconds, memory)
            hearings[model] = await asyncio.to_thread(_recognised, words, heard)
        except (_Unheard, FFmpegError, ValueError) as exc:
            missing[model] = str(exc)[:200] or type(exc).__name__
    return hearings, missing


async def true_clock(source: str, transcript: Transcript, *, workdir: str) -> Transcript:
    """The same words, each at the time it is really said.

    What the machine hears is kept in ``workdir``: a second call does not listen again. One ear
    of macOS is enough. Without any, the transcript comes back as it was.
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
        if not hearings:
            log.warning("word_clock.not_set", missing=missing)
            return transcript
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
    # In most languages macOS has the dictation only. Without it the times are less good.
    tell = log.info if "dictation" in hearings else log.warning
    tell(
        "word_clock.set", words=len(words), moved=moved, missing=missing,
        heard={name: round(len(heard) / len(words), 2) for name, heard in hearings.items()},
    )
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
