"""What the music hears of the voice: when it speaks, how loud, how high."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .sounds import SR, ear

HOP = SR // 100
_LOW, _HIGH = 75.0, 420.0
# Pictures of a sound, for what has to be done octave by octave: half octaves from 200 Hz up.
FRAME, STEP = 2048, 512
EDGES = 180.0 * 2.0 ** (np.arange(12) / 2)


@dataclass(frozen=True)
class Voice:
    level: np.ndarray                 # power of each hundredth of a second
    speaks: np.ndarray                # 0 or 1, the holes inside a sentence filled
    loud: float                       # the power of its loud moments
    heard: float                      # its power while it speaks, as an ear weighs it
    height: float                     # the pitch it comes back to, hertz
    bands: np.ndarray                 # its power in each half octave, one row per picture

    def holes(self, least: float = 0.34) -> list[tuple[float, float]]:
        """Where nobody speaks, in seconds."""
        quiet = np.concatenate([[0], self.speaks < 0.5, [0]]).astype(int)
        turns = np.flatnonzero(np.diff(quiet)) / 100
        return [(a, b) for a, b in zip(turns[::2], turns[1::2], strict=True) if b - a >= least]


def listen(voice: np.ndarray, frames: int) -> Voice:
    x = np.asarray(voice, np.float32)
    if x.ndim == 2:                   # rows or columns, whichever is the pair
        x = x.mean(0 if x.shape[0] <= 2 else 1)
    x = np.pad(x[:frames], (0, max(0, frames - len(x))))
    count = int(np.ceil(frames / HOP))
    padded = np.pad(x, (0, count * HOP - frames)).reshape(count, HOP)
    level = (padded ** 2).mean(1)
    smooth = np.convolve(level, np.ones(3) / 3, "same")
    loud = float(np.percentile(smooth, 92)) + 1e-12
    room = float(np.percentile(smooth, 3)) + 1e-12
    floor = max(loud * 10 ** -3.2, min(loud * 10 ** -1.6, room * 10 ** 0.9))
    speaks = smooth > floor
    said = _filled(speaks, 16, 5)
    heard = (ear(padded.reshape(1, -1))[0].reshape(count, HOP) ** 2).mean(1)
    return Voice(level, said, loud, float(heard[said > 0].mean()) if said.any() else loud,
                 _height(x, speaks), halves(pictures(x)))


def pictures(x: np.ndarray) -> np.ndarray:
    """What is in a sound every hundredth of a second: one spectrum per row."""
    x = np.pad(x, (FRAME, FRAME))
    at = np.arange(0, len(x) - FRAME + 1, STEP)
    window = np.sin(np.pi * (np.arange(FRAME) + 0.5) / FRAME).astype(np.float32)
    return np.fft.rfft(x[at[:, None] + np.arange(FRAME)] * window, axis=1).astype(np.complex64)


def played(spectra: np.ndarray, frames: int) -> np.ndarray:
    """Back to a sound."""
    window = np.sin(np.pi * (np.arange(FRAME) + 0.5) / FRAME).astype(np.float32)
    rows = np.fft.irfft(spectra, FRAME, axis=1).astype(np.float32) * window * (STEP * 2 / FRAME)
    out = np.zeros((len(rows) + FRAME // STEP) * STEP, np.float32)
    for part in range(FRAME // STEP):  # every fourth row touches the next: they go in at once
        some = rows[part::FRAME // STEP]
        out[part * STEP:part * STEP + some.size] += some.ravel()
    return out[FRAME:FRAME + frames]


def halves(spectra: np.ndarray) -> np.ndarray:
    power = np.abs(spectra) ** 2
    cuts = np.round(np.append(EDGES, EDGES[-1] * 2 ** 0.5) * FRAME / SR).astype(int)
    total = np.concatenate([np.zeros((len(power), 1)), np.cumsum(power, axis=1)], axis=1)
    return (total[:, cuts[1:]] - total[:, cuts[:-1]]).astype(np.float32)


def _filled(speaks: np.ndarray, hole: int, least: int) -> np.ndarray:
    """Speech without its shortest gaps, and without clicks."""
    out = speaks.astype(int)
    for value, longest in ((0, hole), (1, least)):
        turns = np.flatnonzero(np.diff(np.concatenate([[1 - value], out, [1 - value]])))
        for a, b in zip(turns[::2], turns[1::2], strict=False):
            if b - a <= longest and a > 0 and b < len(out):
                out[a:b] = 1 - value
    return out


def _height(x: np.ndarray, speaks: np.ndarray) -> float:
    """The usual pitch: the middle of what the voiced moments say."""
    rate, window = SR // 6, 400
    n = len(x) // 6 * 6
    y = x[:n].reshape(-1, 6).mean(1)
    at = np.arange(0, len(y) - window, rate // 100)
    if not len(at):
        return 160.0
    frame = y[at[:, None] + np.arange(window)] * np.hanning(window)
    lag = np.fft.irfft(np.abs(np.fft.rfft(frame, 2 * window)) ** 2)[:, :window]
    own = np.fft.irfft(np.abs(np.fft.rfft(np.hanning(window), 2 * window)) ** 2)[:window]
    lag = lag / (lag[:, :1] + 1e-12) / np.maximum(own / own[0], 0.05)
    low, high = int(rate / _HIGH), int(rate / _LOW)
    best = low + lag[:, low:high].argmax(1)
    sure = lag[np.arange(len(at)), best]
    # An octave too low has nearly the same score: take the highest pitch that is as good.
    for _ in range(2):
        half = np.maximum(low, best // 2)
        better = (best // 2 >= low) & (lag[np.arange(len(at)), half] > 0.9 * sure)
        best = np.where(better, half, best)
    said = speaks[np.minimum(np.arange(len(at)), len(speaks) - 1)]
    kept = best[(sure > 0.6) & (said > 0)]
    return float(rate / np.median(kept)) if len(kept) > 10 else 160.0
