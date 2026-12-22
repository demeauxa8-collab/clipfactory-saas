"""Measured silences and an audio-refined word clock (never model-provided times).

Some ASR engines return contiguous word timestamps: a pause is then hidden inside
the previous word's interval and the word clock alone cannot tighten it. Here the
source audio is measured (short-time energy). A silence that sits on a boundary
between word *i* and word *i+1* moves the end of *i* back and the start of *i+1*
forward to the measured edges. Words only shrink into measured silence; their
order, IDs and spoken cores never change. Every refinement is recorded.
"""

from __future__ import annotations

import math
import subprocess
from dataclasses import dataclass, replace

import numpy as np

from ...models import TranscriptWord

RATE = 16_000


@dataclass(frozen=True)
class Envelope:
    start_s: float
    hop_s: float
    db: np.ndarray

    def time(self, index: int) -> float:
        return self.start_s + index * self.hop_s

    def window(self, start_s: float, end_s: float) -> np.ndarray:
        a = max(0, math.floor((start_s - self.start_s) / self.hop_s))
        b = min(len(self.db), math.ceil((end_s - self.start_s) / self.hop_s))
        return self.db[a:b]


@dataclass(frozen=True)
class SilenceRules:
    min_silence_s: float = 0.25
    hop_s: float = 0.01
    window_s: float = 0.03
    # Threshold = floor + fraction * (speech - floor), in dB, clamped below speech.
    floor_percentile: float = 10
    speech_percentile: float = 90
    fraction: float = 0.3
    min_margin_below_speech_db: float = 18
    edge_pad_s: float = 0.03
    min_word_s: float = 0.08
    max_boundary_distance_s: float = 0.35


@dataclass(frozen=True)
class Refinement:
    left_word: int
    right_word: int
    silence: tuple[float, float]
    left_end: tuple[float, float]
    right_start: tuple[float, float]


def decode_mono(
    ffmpeg: str, source: str, start_s: float, end_s: float, timeout: float
) -> np.ndarray:
    command = [
        ffmpeg,
        "-v",
        "error",
        "-ss",
        f"{max(0.0, start_s):.3f}",
        "-t",
        f"{end_s - start_s:.3f}",
        "-i",
        source,
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(RATE),
        "-f",
        "s16le",
        "-",
    ]
    result = subprocess.run(command, capture_output=True, timeout=timeout, check=True)
    return np.frombuffer(result.stdout, dtype="<i2").astype(np.float32) / 32768.0


def envelope(samples: np.ndarray, start_s: float, rules: SilenceRules) -> Envelope:
    hop = round(rules.hop_s * RATE)
    win = round(rules.window_s * RATE)
    if len(samples) < win:
        return Envelope(start_s, rules.hop_s, np.full(1, -120.0))
    frames = 1 + (len(samples) - win) // hop
    index = np.arange(win)[None, :] + hop * np.arange(frames)[:, None]
    rms = np.sqrt(np.mean(np.square(samples[index]), axis=1))
    db = 20 * np.log10(np.maximum(rms, 1e-6))
    # Frame i covers [i*hop, i*hop + win]; report its centre.
    return Envelope(start_s + rules.window_s / 2, rules.hop_s, db)


def threshold_db(env: Envelope, rules: SilenceRules) -> tuple[float, float, float]:
    floor = float(np.percentile(env.db, rules.floor_percentile))
    speech = float(np.percentile(env.db, rules.speech_percentile))
    value = min(
        floor + rules.fraction * (speech - floor), speech - rules.min_margin_below_speech_db
    )
    return value, floor, speech


def find_silences(env: Envelope, limit_db: float, rules: SilenceRules) -> list[tuple[float, float]]:
    quiet = env.db < limit_db
    result = []
    i = 0
    while i < len(quiet):
        if not quiet[i]:
            i += 1
            continue
        j = i
        while j + 1 < len(quiet) and quiet[j + 1]:
            j += 1
        start, end = env.time(i) - rules.hop_s / 2, env.time(j) + rules.hop_s / 2
        if end - start >= rules.min_silence_s:
            result.append((start, end))
        i = j + 1
    return result


def refine_word_clock(
    words: list[TranscriptWord],
    first: int,
    last: int,
    silences: list[tuple[float, float]],
    rules: SilenceRules,
) -> tuple[list[TranscriptWord], list[Refinement]]:
    """Copy of ``words`` where measured silences between words become real gaps."""
    refined = list(words)
    changes: list[Refinement] = []
    for s0, s1 in silences:
        centre = (s0 + s1) / 2
        best = None
        for i in range(first, last):
            left, right = refined[i], refined[i + 1]
            boundary = (left.end + right.start) / 2
            if (
                left.start + rules.min_word_s <= s0 + rules.edge_pad_s
                and right.end - rules.min_word_s >= s1 - rules.edge_pad_s
                and s0 - rules.max_boundary_distance_s
                <= boundary
                <= s1 + rules.max_boundary_distance_s
            ):
                distance = abs(boundary - centre)
                if best is None or distance < best[0]:
                    best = (distance, i)
        if best is None:
            continue
        i = best[1]
        left, right = refined[i], refined[i + 1]
        # A whole word inside the silence means the ASR and the audio disagree.
        if any(s0 < refined[k].start and refined[k].end < s1 for k in range(first, last + 1)):
            continue
        new_end = max(left.start + rules.min_word_s, min(left.end, s0 + rules.edge_pad_s))
        new_start = min(right.end - rules.min_word_s, max(right.start, s1 - rules.edge_pad_s))
        if new_start - new_end < rules.min_silence_s - 2 * rules.edge_pad_s or (
            new_end >= left.end and new_start <= right.start
        ):
            continue
        refined[i] = replace(left, end=new_end)
        refined[i + 1] = replace(right, start=new_start)
        changes.append(
            Refinement(i, i + 1, (s0, s1), (left.end, new_end), (right.start, new_start))
        )
    return refined, changes


def removed_energy_ok(
    env: Envelope, removed: list[tuple[float, float]], limit_db: float, tolerance_db: float = 3
) -> list[tuple[float, float, float]]:
    """Removed intervals whose loudest frame exceeds the silence limit (should be none)."""
    failures = []
    for start, end in removed:
        frames = env.window(start, end)
        if len(frames) and float(frames.max()) > limit_db + tolerance_db:
            failures.append((start, end, float(frames.max())))
    return failures


def extend_over_sound(
    words: list[TranscriptWord],
    first: int,
    last: int,
    env: Envelope,
    loud_db: float,
    *,
    min_gap_s: float = 0.1,
) -> tuple[list[TranscriptWord], int]:
    """Grow word edges over sound the ASR left outside them.

    The mirror of ``refine_word_clock``: a gap whose edges still carry sound above
    ``loud_db`` (a trailing consonant, a breath onset) shrinks to its quiet core, so a
    pause cut never clips the edge of a syllable. Returns the copy and the edits made.
    """
    out = list(words)
    edits = 0
    for i in range(first, last):
        a, b = out[i].end, out[i + 1].start
        if b - a <= min_gap_s:
            continue
        frames = env.window(a, b)
        if not len(frames):
            continue
        quiet = frames <= loud_db
        if not quiet.any():
            new_a, new_b = b, b  # sound all the way: no pause to cut
        else:
            head = int(quiet.argmax())
            tail = int(quiet[::-1].argmax())
            new_a = a + head * env.hop_s
            new_b = b - tail * env.hop_s
        if new_a > a or new_b < b:
            out[i] = replace(out[i], end=min(new_a, b))
            out[i + 1] = replace(out[i + 1], start=max(new_b, out[i].end))
            edits += 1
    return out, edits
