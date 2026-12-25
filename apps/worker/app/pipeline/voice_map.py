"""One acoustic pass per source. All word ranges are inclusive, zero based.

The ASR gives the order of the words, not proof of silence. In particular a hole
in the text can contain speech, and a single long word can start with a pause.
"""

from __future__ import annotations

import asyncio
import math
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, TypeAlias

from ..models import Transcript, TranscriptWord
from ..settings import get_settings
from .ffmpeg import FFmpegError, _run
from .onset import FRAME_MS, SAMPLE_RATE

try:
    import numpy as np
except ImportError:
    # Minimal workers can still use the original ASR clock.
    np = None

_FRAME = round(SAMPLE_RATE * FRAME_MS / 1000)
_HZ = SAMPLE_RATE // _FRAME
_MIN_QUIET = 6  # 60 ms at a 10 ms hop
_JOIN_SLACK = 0.18  # seconds of leeway at a word boundary
_MAX_LAG = 0.4  # ASR may lead the audio, especially before a long pause
CueKind: TypeAlias = Literal[
    "raised_voice", "whisper", "long_silence", "fast", "slow", "burst_without_words"
]


@dataclass(frozen=True)
class VoiceCue:
    """For a pause or a burst, first and last are the two surrounding words."""

    kind: CueKind
    first: int
    last: int
    start: float
    end: float
    strength: float
    sentence: str


@dataclass(frozen=True)
class VoiceMap:
    """Confidence is a 0..1 indicator of contrast and coverage, not a probability."""

    confidence: float
    _bounds: tuple[tuple[float, float], ...]
    _pauses: tuple[float, ...]
    _scores: tuple[float, ...]
    _counts: tuple[int, ...]
    _cues: tuple[VoiceCue, ...]

    def word_bounds(self, word_index: int) -> tuple[float, float]:
        """Seconds on the source clock, falling back to clipped ASR bounds."""
        if word_index < 0:
            raise IndexError(word_index)
        return self._bounds[word_index]

    def pause_after(self, word_index: int) -> float:
        """Continuous measured quiet, in seconds. Zero also means no supporting evidence."""
        if word_index < 0:
            raise IndexError(word_index)
        return self._pauses[word_index]

    def emphasis(self, first: int, last: int) -> float:
        """Signed local deviations in level and pitch, weighted by audible duration."""
        if not 0 <= first <= last < len(self._bounds):
            raise IndexError((first, last))
        total = self._scores[last + 1] - self._scores[first]
        count = self._counts[last + 1] - self._counts[first]
        return total / count if count else 0.0

    def cues(self) -> list[VoiceCue]:
        """Strongest first, with repeated detections of the same moment suppressed."""
        return list(self._cues)


def _pitch(block: np.ndarray) -> np.ndarray:
    """Semitones above 100 Hz, NaN for unreliable 40 ms frames."""
    # Average down to 4 kHz for periodicity only. Zero padding keeps the two
    # ends of a frame from correlating across the FFT boundary.
    x = block.reshape(-1, 160, 4).mean(axis=2)
    x -= x.mean(axis=1, keepdims=True)
    spectrum = np.fft.rfft(x, n=256)
    corr = np.fft.irfft(spectrum.real**2 + spectrum.imag**2)[:, 9:60]
    # Lags 10..58 at 4 kHz cover about 69..400 Hz, with one extra bin on
    # each side to test for peaks. Use only energy in the overlapping samples.
    power = np.cumsum(x * x, axis=1)
    corr *= 2 / (power[:, -1:] - power[:, 8:59] + power[:, -10:-61:-1] + 1e-8)
    peaks = corr[:, 1:-1]
    peaks = np.where((peaks > corr[:, :-2]) & (peaks >= corr[:, 2:]), peaks, 0)
    # A multiple of the period can have a slightly larger correlation.
    best = peaks.max(axis=1)
    lag = (peaks >= best[:, None] * 0.90).argmax(axis=1) + 10
    return np.where(best >= 0.62, 12 * np.log2(40 / lag), np.nan)


def _features(pcm: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The same dBFS reference as onset.frame_levels_db, with non-overlapping hops."""
    n = len(pcm) // _FRAME
    level = np.empty(n)
    pitch = np.full(n // 4, np.nan)
    # Keep the large FFT work arrays bounded even for hours of source.
    for a in range(0, n, 8192):
        b = min(a + 8192, n)
        x = pcm[a * _FRAME : b * _FRAME].astype(np.float32).reshape(-1, _FRAME) / 32768
        level[a:b] = 10 * np.log10(np.maximum(np.mean(x * x, axis=1), 1e-12))
        if b // 4 > a // 4:
            pitch[a // 4 : b // 4] = _pitch(x[: (b - a) // 4 * 4])
    tone = np.repeat(pitch, 4)
    return level, np.pad(tone, (0, n - len(tone)), constant_values=np.nan)


def _local(
    times: np.ndarray, values: np.ndarray, percentiles: tuple[float, ...], radius: float
) -> np.ndarray:
    """Interpolate overlapping windows so a block boundary cannot create an attack."""
    good = np.isfinite(values)
    t, x = times[good], values[good]
    grid = np.arange(0, times[-1] + radius / 5, radius / 5)
    left = np.searchsorted(t, grid - radius)
    right = np.searchsorted(t, grid + radius, side="right")
    rows = []
    for a, b in zip(left, right, strict=True):
        if b > a:
            window = np.sort(x[a:b])
            rows.append([window[round(p * (b - a - 1))] for p in percentiles])
        else:
            rows.append([0.0] * len(percentiles))
    return np.array([np.interp(times, grid, row) for row in np.asarray(rows).T])


def _relative(times: np.ndarray, values: np.ndarray, minimum: float) -> np.ndarray:
    lo, mid, hi = _local(times, values, (0.25, 0.50, 0.75), 30)
    # The IQR of a normal distribution is about 1.35 standard deviations.
    # A steady note or a compressed mic should not amplify tiny variations.
    return np.clip((values - mid) / np.maximum(minimum, (hi - lo) / 1.349), -5, 5)


def _runs(mask: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    edges = np.diff(mask.astype(np.int8), prepend=0, append=0)
    return np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)


def _activity(level: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    t = np.arange(len(level)) / _HZ
    floor, body = _local(t, level, (0.08, 0.85), 3)
    # During a long pause even the 85th percentile can be room tone. Keep
    # a reference to the voices on either side without using a single peak.
    (shoulders,) = _local(t, level, (0.96,), 6)
    body = np.maximum(body, shoulders - 1)
    threshold = np.maximum(-65, np.clip(floor + 6, body - 24, body - 9))
    active = level > threshold
    starts, ends = _runs(active)
    short = ends - starts <= 2
    for a, b in zip(starts[short], ends[short], strict=True):
        if (level[a:b] - threshold[a:b]).max() < 6:
            active[a:b] = False
    return active, body - floor


def _fit_attack(
    index: int, onset: float, start: np.ndarray, end: np.ndarray, clock: np.ndarray
) -> bool:
    """Reserve room when the next ASR word ends inside the measured pause."""
    if onset < end[index]:
        return True
    # Move at most two shared boundaries, only when every displaced word
    # still has a 40 ms frame before the next anchor. Preserve empty tokens.
    for stop in range(index, min(index + 3, len(end))):
        if clock[stop, 0] == clock[stop, 1]:
            return False
        if end[stop] >= onset + 0.04 * (stop - index + 1):
            for i in range(index, stop):
                end[i] = onset + 0.04 * (i - index + 1)
                start[i + 1] = max(start[i + 1], end[i])
            return True
    return False


def _align(
    transcript: Transcript, duration: float, level: np.ndarray, active: np.ndarray
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    words = transcript.words
    clock = np.array([(w.start, w.end) for w in words], dtype=float)
    if not np.isfinite(clock).all():
        raise ValueError("non-finite ASR clock")
    # Keep the original indices, even for overlapping, empty or truncated words.
    clock = np.maximum.accumulate(clock.clip(0, duration).ravel()).reshape(-1, 2)
    start, end = clock.T.copy()
    frames = np.flatnonzero(active)
    left, right = np.searchsorted(frames, np.rint(clock * _HZ)).T
    audible = left < right
    start[audible] = np.maximum(start[audible], frames[left[audible]] / _HZ)
    end[audible] = np.minimum(end[audible], (frames[right[audible] - 1] + 1) / _HZ)
    pauses = np.zeros(len(words))
    # A single quiet interval must explain the join. Never add up several
    # dips across untranscribed speech or let a pause consume a whole word.
    a, b = _runs(~active)
    keep = (b - a >= _MIN_QUIET) & (a > 0) & (b < len(active))
    a, b = a[keep], b[keep]
    joins = np.searchsorted(clock[:, 1], a / _HZ - _MAX_LAG)
    for u, v, j in zip(a, b, joins, strict=True):
        x, y = u / _HZ, v / _HZ
        length = (v - u) / _HZ
        best, distance = None, math.inf
        # A long pause often fills the *next* word almost to its end.
        # Its leading edge is then a better clock than the next ASR onset.
        for i in range(j, len(words) - 1):
            if clock[i, 0] >= x:
                break
            if not audible[i] or start[i] >= x or length <= pauses[i]:
                continue
            following, finish = clock[i + 1]
            if following == finish or following > y + _JOIN_SLACK:
                continue
            lag = x - clock[i, 1]
            if length < 0.25:
                if lag > _JOIN_SLACK or not audible[i + 1] or y >= end[i + 1]:
                    continue
                cost = abs(lag) + abs(following - y)
            else:
                if y > finish + 0.10 or (not audible[i + 1] and following <= x):
                    continue
                # Do not extend a word across a separate acoustic event.
                if lag > _JOIN_SLACK and active[round(clock[i, 1] * _HZ) : u].mean() < 0.65:
                    continue
                cost = abs(lag) + 0.1 * abs(following - y)
            if cost < distance:
                best, distance = i, cost
        if best is None:
            continue
        i = best
        shoulder = min(level[max(0, u - 24) : u].max(), level[v : v + 24].max())
        if shoulder - np.median(level[u:v]) < 10:
            continue
        if not _fit_attack(i + 1, y, start, end, clock):
            continue
        end[i], start[i + 1] = x, y
        pauses[i] = length
    return start, end, pauses, clock


async def map_voice(
    source: str | Path, transcript: Transcript, *, workdir: str | Path
) -> VoiceMap | None:
    """Decode once, outside the event loop for analysis. Fail open like onset."""
    if np is None or not transcript.words:
        return None
    try:
        settings = get_settings()
        # onset._decode_pcm is for short seeks. Map the full decode from disk
        # instead of keeping two copies of an hour of PCM in Python memory.
        with tempfile.NamedTemporaryFile(dir=workdir, suffix=".s16") as raw:
            code, _, _ = await _run([
                settings.ffmpeg_bin, "-nostdin", "-loglevel", "error", "-y",
                "-i", str(source), "-map", "0:a:0", "-ac", "1", "-ar", str(SAMPLE_RATE),
                "-f", "s16le", raw.name,
            ])
            if code:
                return None
            return await asyncio.to_thread(_analyze, raw.name, transcript)
    except (FFmpegError, OSError, ValueError, TypeError):
        return None


def _sum(values: np.ndarray, left: np.ndarray, right: np.ndarray) -> np.ndarray:
    prefix = np.cumsum(np.r_[0.0, values])
    return prefix[right] - prefix[left]


def _bursts(
    clock: np.ndarray, active: np.ndarray, level: np.ndarray, pitch: np.ndarray
) -> Iterator[VoiceCue]:
    # Use original ASR holes. Trimming a long word must never create a
    # "reaction" out of its own syllables. Leave the sound unidentified.
    a, b = _runs(~active)
    long = b - a >= 16
    first, last = b[long][:-1], a[long][1:]
    holes = np.searchsorted(clock[:, 1], first / _HZ) - 1
    activity = np.r_[0, np.cumsum(active)]
    for u, v, i in zip(first, last, holes, strict=True):
        if not (20 <= v - u <= 120 and 0 <= i < len(clock) - 1):
            continue
        if u / _HZ - clock[i, 1] < 0.15 or clock[i + 1, 0] - v / _HZ < 0.15:
            continue
        # An entire missing sentence is not an isolated reaction. Allow
        # only a little activity at the imprecise edges of the ASR hole.
        left, right = round(clock[i, 1] * _HZ), round(clock[i + 1, 0] * _HZ)
        if activity[u] - activity[left] > 12 or activity[min(right, len(level))] - activity[v] > 12:
            continue
        loud = np.median(level[u:v])
        contrast = loud - max(np.median(level[u - 16 : u]), np.median(level[v : v + 16]))
        if loud > -40 and contrast >= 15:
            # A very low digital floor alone is not evidence of a big reaction.
            strength = min(3.0, contrast / 14, (loud + 50) / 8)
            # A sustained note or an omitted filler vowel often fits this
            # pattern. Rank those below more varied sounds.
            if np.isfinite(pitch[u:v]).mean() > 0.8:
                strength *= 0.5
            yield VoiceCue(
                "burst_without_words", int(i), int(i + 1), u / _HZ, v / _HZ,
                strength,
                "Un son bref ressort nettement sans mot transcrit.",
            )


def _delivery(
    start: np.ndarray, end: np.ndarray, pauses: np.ndarray, counts: np.ndarray,
    voiced: np.ndarray, loudness: np.ndarray, height: np.ndarray, db: np.ndarray,
) -> Iterator[VoiceCue]:
    # Aim for about a second of delivery. A single loud plosive or a few
    # frames of silence on a word boundary are poor evidence of a change.
    n = len(start)
    first = np.arange(n)
    last = np.minimum(n - 1, np.searchsorted(end, start + 0.8))
    total = _sum(counts, first, last + 1)
    pitched = _sum(voiced, first, last + 1)
    level = _sum(loudness * counts, first, last + 1) / np.maximum(total, 1)
    pitch = _sum(height * voiced, first, last + 1) / np.maximum(pitched, 1)
    span = end[last] - start
    eligible = (
        (total >= 45) & (total >= 55 * span) & (span <= 2.2)
        & (_sum(pauses, first, last) < 0.25)
        & (_sum(counts == 0, first, last + 1) == 0)
    )
    for i in np.flatnonzero(eligible):
        j = last[i]
        if pitched[i] >= 0.4 * span[i] * _HZ and (
            level[i] >= 1.6 or (level[i] >= 0.85 and pitch[i] >= 1.1)
        ):
            yield VoiceCue(
                "raised_voice", int(i), int(j), start[i], end[j],
                level[i] + 0.55 * max(0, pitch[i]),
                "La voix monte en volume et en hauteur."
                if pitch[i] >= 0.8 else "La voix devient nettement plus forte.",
            )
        elif level[i] <= -1.6:
            # Check even the loudest syllables against the local peaks.
            # Cuts, fades and applause can drive the mean down on their own.
            a, b = round(start[i] * _HZ), round(end[j] * _HZ)
            around = db[max(0, a - 30 * _HZ) : b + 30 * _HZ]
            peak = np.percentile(db[a:b], 95)
            if peak < -45 or np.percentile(around, 95) - peak < 5:
                continue
            if pitched[i] < 0.3 * (b - a) and (
                j - i < 2 or total[i] < 0.8 * (b - a)
                or np.median(db[a:b]) - np.percentile(around, 10) < 10
            ):
                continue
            yield VoiceCue(
                "whisper", int(i), int(j), start[i], end[j], -level[i],
                "La voix devient beaucoup plus douce.",
            )


def _pace(
    words: list[TranscriptWord], start: np.ndarray, end: np.ndarray,
    counts: np.ndarray, voiced: np.ndarray,
) -> Iterator[VoiceCue]:
    # Compare runs of eight words. Partially compensate for their lengths,
    # and keep silences and missing audio from masquerading as slow speech.
    width = 8
    if len(words) < width:
        return
    first = np.arange(len(words) - width + 1)
    last = first + width - 1
    span = end[last] - start[first]
    lengths = [sum(c.isalnum() for c in w.word) for w in words]
    load = 0.65 + 0.08 * np.minimum(lengths, 10)
    rate = _sum(load, first, last + 1) / np.maximum(span, 0.1)
    gaps = np.r_[start[1:] - end[:-1], 0]
    # Reject implausibly squeezed clocks, unmatched words, long individual
    # holds and pauses. A slow phrase must still contain sustained speech.
    longest = np.lib.stride_tricks.sliding_window_view(end - start, width).max(axis=1)
    ok = (
        (span >= 1.1) & (span <= 5.5) & (longest <= 0.36 * span)
        & (_sum((counts < 3) | (load == 0.65), first, last + 1) == 0)
        & (_sum(gaps >= 0.25, first, last) == 0)
        & (_sum(counts, first, last + 1) >= span * 58)
        & (_sum(voiced, first, last + 1) >= span * 20)
    )
    speed = _relative(start[first], np.where(ok, np.log(rate), np.nan), 0.16)
    for i in np.flatnonzero(np.abs(speed) >= 2.0):
        j = last[i]
        fast = speed[i] > 0
        yield VoiceCue(
            "fast" if fast else "slow", int(i), int(j), start[i], end[j],
            # Slow windows can still include hesitation between syllables.
            abs(speed[i]) * (0.9 if fast else 0.7),
            "Le débit s'accélère nettement." if fast else "Le débit ralentit nettement.",
        )


def _analyze(path: str | Path, transcript: Transcript) -> VoiceMap | None:
    pcm = np.memmap(path, dtype="<i2", mode="r")
    if len(pcm) < _FRAME:
        return None
    level, pitch = _features(pcm)
    active, contrast = _activity(level)
    start, end, pauses, clock = _align(transcript, len(pcm) / SAMPLE_RATE, level, active)
    left = np.minimum(np.rint(start * _HZ).astype(int), len(level))
    right = np.minimum(np.rint(end * _HZ).astype(int), len(level))

    # A quiet but periodic word can itself be the local 8th percentile.
    # Recover it only inside the aligned words, never across a measured pause.
    sounding = active | (np.isfinite(pitch) & (level > -55))
    counts = _sum(sounding, left, right)
    db = _sum(level * sounding, left, right) / np.maximum(counts, 1)
    loudness = _relative(start, np.where(counts > 0, db, np.nan), 3.0)
    loudness = np.nan_to_num(loudness)
    toned = np.isfinite(pitch) & sounding
    voiced = _sum(toned, left, right)
    sums = _sum(np.nan_to_num(pitch) * toned, left, right)
    height = _relative(start, np.where(voiced > 0, sums / np.maximum(voiced, 1), np.nan), 2.5)
    scores = np.where(np.isfinite(height), 0.65 * loudness + 0.35 * height, loudness)
    confidence = np.mean(counts > 0) * np.mean(np.clip((contrast - 6) / 22, 0, 1))
    candidates = [
        *_delivery(start, end, pauses, counts, voiced, loudness, np.nan_to_num(height), level),
        *_pace(transcript.words, start, end, counts, voiced),
        *_bursts(clock, active, level, pitch),
    ]
    for i in np.flatnonzero(pauses >= 0.65):
        seconds = f"{pauses[i]:.2f}".rstrip("0").rstrip(".").replace(".", ",")
        unit = "secondes" if pauses[i] >= 2 else "seconde"
        candidates.append(VoiceCue(
            "long_silence", int(i), int(i + 1), end[i], start[i + 1],
            min(4.5, 1 + 1.4 * pauses[i]),
            f"La voix marque une pause de {seconds} {unit}.",
        ))
    cues = []
    for cue in sorted(candidates, key=lambda x: -x.strength):
        if all(cue.start > c.end + 4 or cue.end + 4 < c.start for c in cues):
            cues.append(cue)
            if len(cues) >= 24:
                break
    # Prefix sums keep repeated editorial queries constant time. No PCM or
    # per-frame arrays survive the one analysis pass.
    return VoiceMap(
        confidence=float(confidence),
        _bounds=tuple(zip(start.tolist(), end.tolist(), strict=True)),
        _pauses=tuple(pauses.tolist()),
        _scores=tuple(np.cumsum(np.r_[0, scores * counts]).tolist()),
        _counts=tuple(np.cumsum(np.r_[0, counts]).astype(int).tolist()),
        _cues=tuple(cues),
    )
