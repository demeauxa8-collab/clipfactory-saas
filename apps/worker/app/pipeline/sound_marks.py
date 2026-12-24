"""What an ear would point at in an episode, read from its sound alone.

``read_envelope`` gives the loudness of the whole source, one byte every 10 ms: what
``v4.loudness`` reads to cut on real silences. It is plain Python, because the editor cannot
work without it and must not depend on an optional package.

``read_marks`` gives the moments a viewer hears without understanding a word: a heavy silence, a
voice that rises, falls or laughs, each with the instant it lands on. No model is paid for it.
Every phrase is compared with what the same voice does around it, never with a fixed level: a
microphone, a room or a calm person would otherwise decide what counts as loud.
"""

from __future__ import annotations

import asyncio
import json
import math
import os
import shutil
import sys
import tempfile
import wave
from array import array
from collections import Counter
from dataclasses import dataclass, field
from itertools import pairwise
from operator import mul
from pathlib import Path

import structlog

from ..models import Transcript, TranscriptWord
from ..settings import get_settings
from .ffmpeg import FFmpegError, _run
from .v4.loudness import Loudness

try:
    import numpy as np
except ImportError:
    np = None  # the envelope still works; the marks need it

log = structlog.get_logger(__name__)

SAMPLE_RATE = 16_000
_FRAME = SAMPLE_RATE // 100  # 10 ms
# Under this a room hums and a table is knocked: nothing a voice says is lost.
_RUMBLE_HZ = 90
_SILENT = 1e-10  # power of digital silence: -100 dB, the zero of the envelope


async def decode_sound(source: str, workdir: str) -> str:
    """The whole source in 16-bit mono samples, on disk. The caller removes the file."""
    descriptor, path = tempfile.mkstemp(suffix=".wav", prefix="sound_", dir=workdir)
    os.close(descriptor)
    try:
        code, _, err = await _run([
            get_settings().ffmpeg_bin, "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
            "-i", str(source), "-map", "0:a:0", "-ac", "1", "-ar", str(SAMPLE_RATE),
            "-af", f"highpass=f={_RUMBLE_HZ}", "-c:a", "pcm_s16le", "-f", "wav", path,
        ])
        if code:
            raise FFmpegError(f"the sound cannot be read: {err.strip()[-300:]}")
        return path
    except BaseException:
        Path(path).unlink(missing_ok=True)
        raise


def envelope_of(path: str) -> bytes:
    """One byte per 10 ms, (dB + 100) * 2: 0 is digital silence, 200 is full scale."""
    out = bytearray()
    with wave.open(path, "rb") as sound:
        while data := sound.readframes(60 * SAMPLE_RATE):
            samples = array("h", data)
            if sys.byteorder == "big":
                samples.byteswap()
            for start in range(0, len(samples) - _FRAME + 1, _FRAME):
                frame = samples[start:start + _FRAME]
                power = sum(map(mul, frame, frame)) / (_FRAME * 32768.0**2)
                out.append(min(255, int(20 * math.log10(power + _SILENT) + 200)))
    return bytes(out)


async def read_envelope(source: str, workdir: str) -> bytes:
    """The loudness of the source every 10 ms, as ``v4.loudness.Loudness`` reads it.

    Raises FFmpegError when the source has no readable sound: there is nothing to edit then.
    """
    path = await decode_sound(source, workdir)
    try:
        return await asyncio.to_thread(envelope_of, path)
    finally:
        Path(path).unlink(missing_ok=True)


# --- the voice, every 20 ms -------------------------------------------------------

_HOP = 2 * _FRAME
_WINDOW = 4 * _FRAME
_BANDS = 24


@dataclass(frozen=True)
class _Voice:
    pitch: np.ndarray  # semitones above 100 Hz, NaN where nothing vibrates
    timbre: np.ndarray  # log energy in 24 bands


def _pitch(frames: np.ndarray) -> np.ndarray:
    """Semitones above 100 Hz, NaN when the window is not periodic (a consonant, a breath)."""
    x = frames.reshape(len(frames), _WINDOW // 4, 4).mean(axis=2)  # 4 kHz is enough for a period
    x = x - x.mean(axis=1, keepdims=True)
    size = x.shape[1]
    spectrum = np.fft.rfft(x, 2 * size)
    echo = np.fft.irfft(spectrum.real**2 + spectrum.imag**2)[:, :62]
    energy = np.cumsum(x * x, axis=1)
    lag = np.arange(62)
    head = energy[:, size - 1 - lag]
    tail = energy[:, -1:] - np.concatenate([np.zeros((len(x), 1)), energy[:, :61]], axis=1)
    echo = echo / (np.sqrt(np.maximum(head * tail, 0)) + 1e-9)
    # lags 10 to 59: 68 to 400 Hz, with one more value on each side to see a peak
    inner = echo[:, 10:60]
    peaks = np.where((inner > echo[:, 9:59]) & (inner >= echo[:, 11:61]), inner, 0)
    best = peaks.max(axis=1)
    # twice the period fits as well as the period itself: take the first that is good enough
    k = (peaks >= best[:, None] * 0.9).argmax(axis=1) + 10
    row = np.arange(len(x))
    a, b, c = echo[row, k - 1], echo[row, k], echo[row, k + 1]
    bend = a - 2 * b + c
    sharp = np.abs(bend) > 1e-9
    k = k + np.where(sharp, 0.5 * (a - c) / np.where(sharp, bend, 1), 0).clip(-0.5, 0.5)
    return np.where(best >= 0.55, 12 * np.log2(4000 / k / 100), np.nan)


def _filters() -> np.ndarray:
    """Bands as wide as an ear hears them, from 100 Hz to 7.6 kHz."""
    mel = np.linspace(2595 * np.log10(1 + 100 / 700), 2595 * np.log10(1 + 7600 / 700), _BANDS + 2)
    edge = 700 * (10 ** (mel / 2595) - 1)
    hz = np.fft.rfftfreq(1024, 1 / SAMPLE_RATE)
    rising = (hz - edge[:-2, None]) / (edge[1:-1] - edge[:-2])[:, None]
    falling = (edge[2:, None] - hz) / (edge[2:] - edge[1:-1])[:, None]
    return np.clip(np.minimum(rising, falling), 0, None).astype(np.float32)


def _listen(path: str) -> _Voice:
    with wave.open(path, "rb") as sound:
        samples = np.frombuffer(sound.readframes(sound.getnframes()), "<i2")
    count = len(samples) // _HOP
    edge = np.zeros(_WINDOW, "<i2")
    padded = np.concatenate([edge[:(_WINDOW - _HOP) // 2], samples, edge])
    shape = np.hanning(_WINDOW).astype(np.float32)
    filters = _filters().T
    pitch = np.empty(count)
    timbre = np.empty((count, _BANDS), np.float32)
    for a in range(0, count, 4096):  # an hour of sound never sits in memory as windows
        b = min(count, a + 4096)
        part = padded[a * _HOP:(b - 1) * _HOP + _WINDOW]
        frames = np.lib.stride_tricks.sliding_window_view(part, _WINDOW)[::_HOP] / np.float32(32768)
        pitch[a:b] = _pitch(frames)
        power = np.abs(np.fft.rfft(frames * shape, 1024)) ** 2
        timbre[a:b] = np.log(power.astype(np.float32) @ filters + 1e-7)
    return _Voice(pitch, timbre)


# --- phrases, and who says them ----------------------------------------------------

_HELD = 18  # frames: a hole shorter than this does not end a breath
_CLICK = 6  # frames: a sound shorter than this is not a voice
_LONG = 450  # frames: past this, one level no longer describes the phrase


@dataclass
class _Phrases:
    """One line per phrase. Times in seconds, levels in dB, pitches in semitones."""

    start: np.ndarray
    end: np.ndarray
    level: np.ndarray
    pitch: np.ndarray
    voiced: np.ndarray  # share of the phrase that vibrates
    letters: np.ndarray  # said in it
    opens: np.ndarray  # starts a sentence
    closes: np.ndarray  # 1 when it ends one, -1 on a word nobody stops on: « tu », « de », « si »
    who: np.ndarray = field(default_factory=lambda: np.zeros(0))  # 1 main voice, -1 another
    louder: np.ndarray = field(default_factory=lambda: np.zeros(0))  # than the same voice around
    higher: np.ndarray = field(default_factory=lambda: np.zeros(0))
    jump: np.ndarray = field(default_factory=lambda: np.zeros(0))  # from the phrase just before

    @property
    def seconds(self) -> np.ndarray:
        return self.end - self.start

    @property
    def before(self) -> np.ndarray:
        """Silence before each phrase."""
        return np.concatenate([[1.0], self.start[1:] - self.end[:-1]])

    @property
    def after(self) -> np.ndarray:
        return np.concatenate([self.start[1:] - self.end[:-1], [1.0]])


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    edges = np.diff(np.concatenate([[0], mask.astype(np.int8), [0]]))
    first, last = np.flatnonzero(edges == 1).tolist(), np.flatnonzero(edges == -1).tolist()
    return list(zip(first, last, strict=True))


def _breaths(envelope: np.ndarray, threshold: int) -> list[tuple[int, int]]:
    """What is said without a stop, in frames of 10 ms."""
    out: list[tuple[int, int]] = []
    for a, b in _runs(envelope >= threshold):
        if out and a - out[-1][1] < _HELD:
            out[-1] = (out[-1][0], b)
        else:
            out.append((a, b))
    return [(a, b) for a, b in out if b - a >= _CLICK]


def _cut(
    breaths: list[tuple[int, int]], envelope: np.ndarray, words: list[TranscriptWord]
) -> list[tuple[int, int]]:
    """A person in a hurry says ten sentences in one breath: cut where a sentence ends, on the
    quietest instant between the two words, then wherever a piece is still too long."""
    calm = np.convolve(envelope.astype(float), np.ones(5) / 5, "same")
    ends = sorted(
        (words[i].end + words[i + 1].start) / 2 * 100
        for i in range(len(words) - 1) if words[i].word.strip()[-1:] in tuple(".?!…,;:")
    )
    out = []
    marks = np.array(ends)
    for a, b in breaths:
        cuts = [a]
        for t in marks[np.searchsorted(marks, a + 60):np.searchsorted(marks, b - 60)]:
            low, high = max(cuts[-1] + 60, int(t) - 12), min(b - 60, int(t) + 13)
            if high > low:
                cuts.append(low + int(calm[low:high].argmin()))
        cuts.append(b)
        pieces = list(pairwise(cuts))
        while pieces:
            u, v = pieces.pop(0)
            if v - u <= _LONG:
                out.append((u, v))
                continue
            middle = u + 80 + int(calm[u + 80:v - 80].argmin())
            pieces[:0] = [(u, middle), (middle, v)]
    return out


def _measure(
    phrases: list[tuple[int, int]], envelope: np.ndarray, voice: _Voice, words: list[TranscriptWord]
) -> _Phrases:
    level = envelope / 2 - 100
    middles = np.array([(w.start + w.end) / 2 for w in words])
    stops = np.array([w.word.strip()[-1:] in tuple(".?!…") for w in words] + [True])
    said = np.cumsum([0] + [sum(map(str.isalnum, w.word)) for w in words])
    rows, lasts = [], []
    for a, b in phrases:
        pitch = voice.pitch[a // 2:max(a // 2 + 1, (b + 1) // 2)]
        heard = np.isfinite(pitch)
        first, last = np.searchsorted(middles, [a / 100 - 0.05, b / 100 + 0.05])
        lasts.append(int(last) - 1 if last > first else -1)
        rows.append((
            a / 100, b / 100, np.percentile(level[a:b], 80),
            np.median(pitch[heard]) if heard.sum() > 3 else np.nan,
            heard.mean() if len(heard) else 0.0, said[last] - said[first],
            last > first and stops[first - 1], last > first and stops[last - 1],
        ))
    out = _Phrases(*np.array(rows, float).T)
    paused = {word for word, after in zip(lasts, out.after, strict=True) if after >= 0.3}
    hanging = _hanging(words, paused)
    for i, word in enumerate(lasts):
        if word >= 0 and not out.closes[i] and _plain(words[word]) in hanging:
            out.closes[i] = -1
    return out


def _plain(word: TranscriptWord) -> str:
    return "".join(filter(str.isalnum, word.word.lower()))


def _hanging(words: list[TranscriptWord], paused: set[int]) -> set[str]:
    """The words of this episode people hardly ever stop on, in any language: a stop there is
    somebody looking for what comes next."""
    said = Counter(map(_plain, words))
    held = Counter(_plain(words[i]) for i in paused if i >= 0)
    usual = len(paused) / max(1, len(words))
    return {word for word, n in said.items() if (held[word] + 6 * usual) / (n + 6) < usual / 2}


def _timbre(voice: _Voice, first: int, last: int) -> tuple[np.ndarray | None, int]:
    """What a stretch of voice sounds like, whatever its level; how much of it there is to hear."""
    heard = np.isfinite(voice.pitch[first:last])
    if heard.sum() < 8:
        return None, 0
    bands = voice.timbre[first:last][heard]
    bands = bands - bands.mean(axis=1, keepdims=True)
    pitch = [np.median(voice.pitch[first:last][heard]) * 0.35]
    sound = np.concatenate([bands.mean(axis=0), bands.std(axis=0) / 2, pitch])
    return sound, min(150, int(heard.sum()))


def _tell_voices(
    phrases: _Phrases, breaths: list[tuple[int, int]], voice: _Voice
) -> np.ndarray:
    """1 for the voice that talks the most, -1 for the others, all 1 when only one is heard.

    Two groups by timbre and pitch, with one shared spread: no model, no name.
    """
    alone = np.ones(len(phrases.start))
    pieces, mass = [], []
    for first, last in breaths:  # three seconds of a voice are enough to know it
        edges = np.linspace(first, last, max(1, round((last - first) / 300)) + 1).astype(int) // 2
        for a, b in pairwise(edges):
            sound, heard = _timbre(voice, a, b)
            if heard >= 30:
                pieces.append(sound)
                mass.append(heard)
    if len(pieces) < 40:
        return alone
    x = np.array(pieces)
    usual = x.mean(axis=0)
    axes = np.linalg.svd(x - usual, full_matrices=False)[2][:12].T
    x = (x - usual) @ axes
    centres, shape = _two_groups(x, np.array(mass, float))
    if centres is None:
        return alone
    # Any one voice can be split in two halves, but those alternate at random; two people are
    # further apart, and each keeps talking for a while.
    first = _far(x, centres[0], shape) < _far(x, centres[1], shape)
    alternate = (first[1:] != first[:-1]).mean() / (2 * first.mean() * (1 - first.mean()))
    if _far(centres[:1], centres[1], shape)[0] * (1 - alternate) < _TWO_VOICES:
        return alone
    lean = np.zeros(len(phrases.start))
    for i, (start, end) in enumerate(zip(phrases.start, phrases.end, strict=True)):
        sound, heard = _timbre(voice, int(start * 50), int(end * 50) + 1)
        if heard:
            here = ((sound - usual) @ axes)[None]
            lean[i] = (_far(here, centres[1], shape) - _far(here, centres[0], shape))[0]
            lean[i] *= heard / 150
    if lean @ phrases.seconds < 0:
        lean = -lean
    return _follow(lean.clip(-24, 24), phrases.before)


def _far(x: np.ndarray, centre: np.ndarray, shape: np.ndarray) -> np.ndarray:
    """Squared distance of each line to a centre, in units of the spread."""
    return np.einsum("ij,jk,ik->i", x - centre, shape, x - centre)


def _two_groups(x: np.ndarray, weight: np.ndarray) -> tuple[np.ndarray | None, np.ndarray]:
    """The two centres and the inverse spread that explain the points best."""
    size = x.shape[1]
    floor = np.eye(size) * 1e-3 * x.var(axis=0).mean()
    draw = np.random.default_rng(0)
    best = None, np.eye(size)
    lowest = math.inf
    for _ in range(12):
        centres = x[draw.choice(len(x), 2, replace=False)]
        shape = np.eye(size) / x.var(axis=0).mean()
        for _ in range(40):
            far = np.stack([_far(x, c, shape) for c in centres], axis=1)
            group = far.argmin(axis=1)
            if np.bincount(group, minlength=2).min() < 5:
                break
            centres = np.stack([
                np.average(x[group == k], axis=0, weights=weight[group == k]) for k in (0, 1)
            ])
            rest = x - centres[group]
            spread = (rest * weight[:, None]).T @ rest / weight.sum() + floor
            shape = np.linalg.inv(spread)
        else:
            cost = np.linalg.slogdet(spread)[1]
            if cost < lowest:
                best, lowest = (centres, shape), cost
    return best


def _follow(lean: np.ndarray, before: np.ndarray) -> np.ndarray:
    """A word or two say little about a timbre, and people do not swap at every word: the most
    likely path through the whole episode, where a change of voice has a price."""
    scores = [(lean[0], -lean[0])]
    origins = []
    for value, silence in zip(lean[1:], before[1:], strict=True):
        price = _SWAP if silence < 1.5 else 0.6 * _SWAP
        main, other = scores[-1]
        origins.append((main < other - price, other < main - price))
        scores.append((max(main, other - price) + value, max(other, main - price) - value))
    main = scores[-1][0] >= scores[-1][1]
    path = [main]
    for left_main, left_other in reversed(origins):
        main = (not left_main) if main else left_other
        path.append(main)
    return np.where(np.array(path[::-1]), 1.0, -1.0)


# How far apart two timbres are, times how long each lasts: 0 to 3.5 on people taken one by one,
# 7 to 35 on conversations.
_TWO_VOICES = 5.0
_SWAP = 4.0


def _compare(phrases: _Phrases) -> None:
    """How far each phrase is from what the same voice does in the seconds around."""
    seconds, count = phrases.seconds, len(phrases.start)
    middle = (phrases.start + phrases.end) / 2
    phrases.louder, phrases.higher = np.zeros(count), np.zeros(count)
    order = np.arange(count)
    for i in range(count):
        for radius in (20, 45, 120):
            low, high = np.searchsorted(middle, [middle[i] - radius, middle[i] + radius])
            around = order[low:high]
            around = around[
                (around != i) & (phrases.who[around] == phrases.who[i]) & (seconds[around] > 0.4)
            ]
            if seconds[around].sum() > 8:
                break
        for source, target in ((phrases.level, phrases.louder), (phrases.pitch, phrases.higher)):
            values = source[around]
            known = np.isfinite(values)
            if known.sum() < 3 or not np.isfinite(source[i]):
                continue
            rank = np.argsort(values[known])
            share = np.cumsum(seconds[around][known][rank])
            target[i] = source[i] - values[known][rank][np.searchsorted(share, share[-1] / 2)]
    phrases.higher = phrases.higher.clip(-8, 8)  # past this the pitch was misread
    same = (phrases.who == np.roll(phrases.who, 1)) & (phrases.before < 3)
    same[:1] = False
    phrases.jump = np.where(same, phrases.level - np.roll(phrases.level, 1), 0)


# --- moments -----------------------------------------------------------------------


@dataclass
class _Moment:
    kind: str
    start: float
    end: float
    at: float  # the instant it lands on: where a hit or a hard stop belongs
    strength: float  # compares with its own kind only: see _RARE
    who: float = 0.0
    louder: float = 0.0
    higher: float = 0.0


# The strength a moment of each kind reaches 64, 32, 16, 8, 4, 2, 1 and 0.5 times an hour, counted
# on six recordings of all sorts: decibels, seconds and probabilities do not compare, this does.
_RARE = {
    "silence": (0.88, 1.25, 1.59, 1.89, 2.29, 2.75, 3.40, 3.89),
    "monte": (1.17, 1.39, 1.61, 1.82, 2.03, 2.25, 2.47, 2.68),
    "tombe": (1.20, 1.51, 1.85, 2.10, 2.23, 2.63, 2.88, 2.93),
    "rire": (0.85, 1.30, 1.73, 2.48, 2.83, 3.36, 3.97, 4.37),
}
_NEAR = 4.0  # seconds: a silence, then a voice that falls: one strong moment, they lift each other
_STOP = 0.8  # seconds: from here on, a hole is a silence, and what follows is another moment
_MOMENT = 6.0  # seconds: past this, a change of tone is the new tone
_LAUGH = 0.25  # under this the classifier hears laughs everywhere
_AROUND = 0.6  # seconds of sound kept on each side of a laugh to find its edges


def _silences(
    phrases: _Phrases, turns: list[_Moment], envelope: np.ndarray, threshold: int
) -> list[_Moment]:
    """A stop is heavy when it is long, clean, after a whole sentence, before a change of tone."""
    follows = {turn.start: turn.strength for turn in turns}
    out = []
    for i in np.flatnonzero(phrases.before[1:] >= _STOP):
        start, end = phrases.end[i], phrases.start[i + 1]
        room = np.percentile(envelope[round(start * 100):round(end * 100)], 75)
        clean = np.clip((threshold - room) / 30, 0, 1)
        change = min(1.5, follows.get(end, 0) / 2)
        strength = np.clip(np.log2((end - start) / 0.6), 0, 3)  # the ear counts in doublings
        strength *= 0.7 + 0.3 * clean + 0.35 * change + 0.3 * phrases.closes[i]
        if phrases.who[i] != phrases.who[i + 1]:
            strength *= 0.85  # the other person was only thinking of an answer
        out.append(_Moment("silence", start, end, start, float(strength)))
    return out


def _attack(envelope: np.ndarray, start: float, end: float) -> float:
    """The instant a stretch bursts out: its steepest rise that reaches the loud part of it."""
    a, b = max(0, round(start * 100) - 5), round(end * 100)
    calm = np.convolve(envelope[a:b + 16].astype(float), np.ones(3) / 3, "same")
    if len(calm) < 24:
        return start
    climb = calm[6:-10] - calm[:-16]
    reach = np.lib.stride_tricks.sliding_window_view(calm[6:], 11).max(axis=1)
    climb[reach[:len(climb)] < np.percentile(calm, 90) - 8] = -1
    return min(end, max(start, (a + int(climb.argmax()) + 3) / 100))


def _turns(phrases: _Phrases, envelope: np.ndarray) -> list[_Moment]:
    """A voice that rises or falls against itself, for as long as it stays there."""
    up = (phrases.louder / 3).clip(0, 5) + (phrases.higher / 3).clip(0, 2)
    down = (-phrases.louder / 3).clip(0, 5) + (-phrases.higher / 4).clip(0, 1.5)
    way = np.where(up >= down, np.where(up >= 1, 1, 0), np.where(down >= 1, -1, 0))
    # a cry has no word, but it vibrates; a murmur needs words, or it is only a breath
    murmur = (phrases.letters > 0) & (phrases.voiced >= 0.15)
    way[(way > 0) & (phrases.voiced < 0.4) | (way < 0) & ~murmur] = 0
    out, i, count = [], 0, len(way)
    while i < count:
        j = i + 1
        if not way[i]:
            i = j
            continue
        while (
            j < count and way[j] == way[i] and phrases.who[j] == phrases.who[i]
            and phrases.before[j] < _STOP
        ):
            j += 1
        following, size = j, up if way[i] > 0 else down
        while size[i] < 0.7 * size[i:j].max():
            i += 1  # the mark stands where the change is heard, not where it creeps in
        while j - i > 1 and phrases.end[j - 1] - phrases.start[i] > _MOMENT:
            j -= 1  # it lasts, but it is the start that is heard
        top, seconds = i + int(size[i:j].argmax()), phrases.seconds[i:j]
        if seconds.sum() >= 0.35:
            # 1 is enough to be heard: most of a second of voice, or ten letters said low
            said = (seconds * phrases.voiced[i:j]).sum() / 0.8 if way[i] > 0 else (
                phrases.letters[i:j].sum() / 10
            )
            alone = (min(phrases.before[i], 1) + min(phrases.after[j - 1], 1)) / 2
            whole = (phrases.opens[i] + phrases.closes[j - 1]) / 2
            strength = size[top] + 0.5 * np.clip(way[i] * phrases.jump[i] / 4, 0, 2)
            strength *= (1 + (alone + whole) / 4) * math.sqrt(np.clip(said, 0.4, 1.3))
            start, end = phrases.start[i], phrases.end[j - 1]
            out.append(_Moment(
                "monte" if way[i] > 0 else "tombe", start, end,
                _attack(envelope, start, end) if way[i] > 0 else start,
                float(strength / 3), phrases.who[i], phrases.louder[top], phrases.higher[top],
            ))
        i = following
    return out


@dataclass
class _Heard:
    """What the sound classifier built into macOS knows of the episode; nothing without it."""

    laughs: list[tuple[float, float, float]] = field(default_factory=list)  # start, end, strength
    music: np.ndarray = field(default_factory=lambda: np.zeros(0))  # seconds of it, nobody talking


async def _classify(path: str, *options: str) -> tuple[np.ndarray, dict[str, np.ndarray]]:
    """Where each window starts, and how sure each kind of sound is in it (native/soundmap)."""
    tool = get_settings().soundmap_bin
    code, answer, errors = await _run([tool, *options, path], timeout_seconds=600)
    if code:
        raise ValueError(errors.strip()[-200:] or f"exit {code}")
    heard = json.loads(answer)
    starts = np.array(heard["starts"], float)
    likely = {kind: np.array(values, float) for kind, values in heard["values"].items()}
    if any(len(values) != len(starts) for values in likely.values()):
        raise ValueError("as many windows as values were expected")
    return starts, likely


async def _hear(path: str, workdir: str, most: int) -> _Heard:
    """The laughs and the music. Where the tool is missing, the other marks do without it."""
    if not os.access(get_settings().soundmap_bin, os.X_OK):
        log.info("sound_marks.not_classified", reason="tool_not_built")
        return _Heard()
    try:
        starts, likely = await _classify(path)
        music = starts[(likely["music"] >= 0.5) & (likely["speech"] < 0.3)]
        laughs = _laughter(starts, likely["laugh"])[:most]
        return _Heard(await _sharpen(path, workdir, laughs) if laughs else [], music)
    except (FFmpegError, OSError, ValueError, KeyError, TypeError, wave.Error) as exc:
        log.warning("sound_marks.not_classified", reason=str(exc)[:200])
        return _Heard()


def _laughter(starts: np.ndarray, likely: np.ndarray) -> list[tuple[float, float, float]]:
    """(start, end, strength) of each laugh, to the second, the surest and longest first."""
    spans: list[tuple[int, int]] = []
    for a, b in _runs(likely > _LAUGH):
        if spans and a - spans[-1][1] <= 2:  # a second of breath does not end a laugh
            spans[-1] = (spans[-1][0], b)
        else:
            spans.append((a, b))
    found = []
    for a, b in spans:
        surely = likely[a:b].max() + 0.15 * (likely[a:b] - _LAUGH).clip(0).sum()
        found.append((float(starts[a]), float(starts[b - 1]) + 1, 3.3 * float(surely)))
    return sorted(found, key=lambda laugh: -laugh[2])


async def _sharpen(
    path: str, workdir: str, laughs: list[tuple[float, float, float]]
) -> list[tuple[float, float, float]]:
    """The same laughs, listened to again every 50 ms for the instant they start and end."""
    folder = Path(tempfile.mkdtemp(dir=workdir))
    try:
        close = str(folder / "laughs.wav")
        begins = await asyncio.to_thread(_gather, path, close, laughs)
        starts, likely = await _classify(close, "--window", "0.5", "--overlap", "0.9")
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    out = []
    for (start, end, strength), begin in zip(laughs, begins, strict=True):
        here = (starts >= begin) & (starts <= begin + end - start + 2 * _AROUND - 0.5)
        near, times = likely["laugh"][here], starts[here] - begin + start - _AROUND
        sure = near > max(_LAUGH, 0.45 * near.max(initial=0))
        if sure.any():
            # a window of half a second knows the laugh once two fifths of it are inside
            start, end = float(times[sure][0]) + 0.2, float(times[sure][-1]) + 0.3
        out.append((max(0.0, start), max(end, start + 0.2), strength))
    return out


def _gather(path: str, target: str, spans: list[tuple[float, float, float]]) -> list[float]:
    """Copy each span, with some sound around, into one short file; where each one begins there."""
    begins = []
    with wave.open(path, "rb") as sound, wave.open(target, "wb") as out:
        out.setparams((1, 2, SAMPLE_RATE, 0, "NONE", ""))
        written = 0
        for start, end, _ in spans:
            size = round((end - start + 2 * _AROUND) * SAMPLE_RATE)
            first = round((start - _AROUND) * SAMPLE_RATE)
            sound.setpos(min(max(0, first), sound.getnframes()))
            data = bytes(2 * max(0, -first)) + sound.readframes(size - max(0, -first))
            out.writeframes(data.ljust(2 * size, bytes(1)))
            begins.append(written / SAMPLE_RATE)
            written += size
    return begins


def _laughs(
    heard: list[tuple[float, float, float]], phrases: _Phrases, envelope: np.ndarray
) -> list[_Moment]:
    out = []
    for start, end, strength in heard:
        k = max(0, int(np.searchsorted(phrases.start, (start + end) / 2, "right")) - 1)
        at = min(end, _attack(envelope, start, start + 0.4))
        out.append(_Moment("rire", start, end, at, strength, phrases.who[k]))
    return out


def _moments(
    phrases: _Phrases, envelope: np.ndarray, threshold: int, heard: _Heard
) -> list[_Moment]:
    turns = []
    for turn in _turns(phrases, envelope):  # a jingle is not a voice, however high it goes
        shared = np.minimum(turn.end, heard.music + 1) - np.maximum(turn.start, heard.music)
        if shared.max(initial=0) < min(0.5, (turn.end - turn.start) / 2):
            turns.append(turn)
    silences = _silences(phrases, turns, envelope, threshold)
    return [*turns, *silences, *_laughs(heard.laughs, phrases, envelope)]


def _said(moments: list[_Moment], words: list[TranscriptWord]) -> list[_Moment]:
    """Those that belong to the talk: nobody speaks after the blank that follows the goodbye."""
    if not words:
        return moments
    first, last = words[0].start, words[-1].end

    def told(m: _Moment) -> bool:
        if m.kind == "silence":
            return first < m.start and m.end < last
        return first < m.end and m.start < last

    return [m for m in moments if told(m)]


def _weigh(moments: list[_Moment], hours: float) -> np.ndarray:
    """How rare each moment is: 0 when an hour holds 64 like it, one more each time it holds half.

    Half of it is counted on other recordings, half on this one: a laugh is worth less where people
    laugh all along, and a flat episode has no heavy silence just because one is its longest.
    """
    rare = np.zeros(len(moments))
    for kind, scale in _RARE.items():
        group = np.array([i for i, m in enumerate(moments) if m.kind == kind], int)
        strength = np.array([moments[i].strength for i in group], float)
        place = np.empty(len(group))
        place[np.argsort(-strength, kind="stable")] = np.arange(len(group)) + 1
        elsewhere = np.interp(strength, scale, range(len(scale)))
        elsewhere += (strength / scale[0] - 1).clip(max=0) + (strength - scale[-1]).clip(0)
        rare[group] = (elsewhere + np.log2(64 * hours / place)) / 2
    lift, spare = np.zeros(len(moments)), rare.clip(0)
    order = sorted(range(len(moments)), key=lambda i: moments[i].start)
    for place, i in enumerate(order):
        for j in order[place + 1:]:
            apart = max(0.0, moments[j].start - moments[i].end)
            if apart >= _NEAR:
                break
            lift[i] += (1 - apart / _NEAR) * spare[j]
            lift[j] += (1 - apart / _NEAR) * spare[i]
    return rare + (lift / 4).clip(0, 1.5)


def _same(m: _Moment, k: _Moment) -> bool:
    """Two phrases of one rise are one rise; a voice that rises as it laughs is one laugh."""
    apart = max(m.start - k.end, k.start - m.end)
    if m.kind == k.kind and m.who == k.who:
        return apart <= 0.25
    if {m.kind, k.kind} == {"rire", "monte"}:
        return apart < 0
    return -apart > 0.5 * min(m.end - m.start, k.end - k.start)


def _choose(moments: list[_Moment], hours: float, limit: int) -> list[tuple[_Moment, float]]:
    """The rarest moments and how rare they are, rarest first. A flat episode has fewer."""
    weight = _weigh(moments, hours)
    kept: list[tuple[_Moment, float]] = []
    for i in np.argsort(-weight, kind="stable"):
        if weight[i] < 0 or len(kept) >= limit:
            break
        if not any(_same(moments[i], k) for k, _ in kept):
            kept.append((moments[i], float(weight[i])))
    return kept


def _tell(m: _Moment, people: int) -> str:
    """What is heard, in a few words anybody would use."""
    if m.kind == "silence":
        heavy = "silence lourd" if m.end - m.start >= 1.4 else "silence"
        return f"{heavy} de {f'{m.end - m.start:.1f}'.replace('.', ',')} s"
    voice = "la voix" if people < 2 or m.who > 0 else "l'autre voix"
    if m.kind == "rire":
        laugh = "rire" if m.strength >= 1.5 else "petit rire"
        return "éclat de rire" if m.strength >= 2.4 else laugh
    if m.kind == "monte":
        if m.louder >= 8:
            return f"{voice} explose"
        if m.louder >= 4:
            return f"{voice} monte d'un coup" if m.higher >= 3 else f"{voice} devient forte"
        return f"{voice} monte" if m.higher < 3 else f"{voice} part dans l'aigu"
    if m.louder <= -11:
        return f"{voice} tombe, presque un murmure"
    if m.louder <= -4:
        return f"{voice} tombe, grave" if m.higher <= -3 else f"{voice} tombe"
    return f"{voice} se fait grave" if m.higher <= -3 else f"{voice} baisse"


def _write(kept: list[tuple[_Moment, float]], people: int) -> list[dict]:
    """``sons.json``: in the order of the episode."""
    out = []
    for place, (m, rare) in enumerate(kept):  # rarest first
        mark = {
            "from": round(float(m.start), 2), "to": round(float(m.end), 2),
            "what": _tell(m, people),
            # 5 comes twice an hour at most, 4 six times, 3 thirteen times, 2 thirty times
            "force": 1 + sum(rare >= least for least in (1, 2.25, 3.5, 5)), "kind": m.kind,
            # a laugh changes the timbre: whose it is cannot be told by ear alone
            "who": None if people < 2 or m.kind in ("silence", "rire")
            else "voix principale" if m.who > 0 else "autre voix",
            "at": round(float(m.at), 2), "rank": place + 1,
        }
        if m.kind == "silence":
            mark["seconds"] = round(float(m.end - m.start), 2)
        elif m.kind != "rire":
            mark |= {"db": round(float(m.louder), 1), "semitones": round(float(m.higher), 1)}
        out.append(mark)
    return sorted(out, key=lambda mark: (mark["from"], mark["to"]))


def _marks(
    path: str, transcript: Transcript, heard: _Heard, limit: int
) -> list[dict]:
    data = envelope_of(path)
    envelope, threshold = np.frombuffer(data, np.uint8).astype(int), Loudness(data).threshold
    breaths = _breaths(envelope, threshold)
    if not breaths or limit < 1:
        return []
    voice = _listen(path)
    phrases = _measure(_cut(breaths, envelope, transcript.words), envelope, voice, transcript.words)
    phrases.who = _tell_voices(phrases, breaths, voice)
    _compare(phrases)
    moments = _said(_moments(phrases, envelope, threshold, heard), transcript.words)
    kept = _choose(moments, len(envelope) / 360000, limit)
    return _write(kept, len(set(phrases.who.tolist())))


async def read_marks(
    source: str, transcript: Transcript, *, workdir: str, limit: int = 80
) -> list[dict]:
    """What is heard in the episode, ``limit`` moments at most, in the format of ``sons.json``.

    Each one has ``from`` and ``to`` (seconds), ``what`` (a few words, in French), ``force`` from 1
    to 5, ``kind`` (silence, monte, tombe, rire), ``who`` when two voices are heard, and ``at``:
    the instant it lands on, where a hit or a hard stop belongs. An empty list means that nothing
    could be heard, never that the episode is flat; the reason is in the log.
    """
    if np is None:
        log.warning("sound_marks.unavailable", reason="numpy_missing")
        return []
    path = None
    try:
        path = await decode_sound(source, workdir)
        heard = await _hear(path, workdir, limit // 3)
        return await asyncio.to_thread(_marks, path, transcript, heard, limit)
    except (FFmpegError, OSError, ValueError, ArithmeticError, wave.Error) as exc:
        log.warning("sound_marks.unavailable", reason=str(exc)[:200])
        return []
    finally:
        if path:
            Path(path).unlink(missing_ok=True)
