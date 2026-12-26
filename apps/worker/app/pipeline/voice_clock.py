"""Where the voice really stops: the sound itself, next to the word clock.

A clipper cuts dead air on the waveform. The ASR gives a time to every word, not
the moment the voice dies out: on three measured episodes it went on for 0.12 to
0.32 s (median) after the time given to the last word before a pause, and for
half a second in one case out of ten. A cut on the word clock eats the end of
words. And a silence is sometimes counted inside the word that follows it.

One pass over the sound (0.4 s for 18 minutes) gives its level every 10 ms; a
pause is a run of frames far below the voices around it. Under music nothing is
ever quiet: only a long gap of the word clock is then cut, with room on each
side. No second here comes from a language model.
"""

from __future__ import annotations

import asyncio
import math
import os
import sys
import tempfile
from array import array
from bisect import bisect_right
from collections.abc import Sequence
from dataclasses import replace
from operator import mul

from ..models import Transcript, TranscriptWord
from ..settings import get_settings
from .ffmpeg import FFmpegError, _run

SAMPLE_RATE = 16_000
FRAMES_PER_SECOND = 100
_FRAME = SAMPLE_RATE // FRAMES_PER_SECOND
_FLOOR_DB = -120.0

# Quiet is judged against the voices around it, not against a fixed level.
QUIET_DROP_DB = 20.0
_VOICE_PERCENTILE = 0.9
_VOICE_STEP = 5 * FRAMES_PER_SECOND
_VOICE_CONTEXT = 10 * FRAMES_PER_SECOND
_CLICK_FRAMES = 2  # a click this short does not end a silence
MIN_QUIET_SECONDS = 0.2
MIN_GLUED_SECONDS = 0.15
MIN_WORD_SECONDS = 0.08
_NO_TIME_SECONDS = 0.04  # what a word timed at zero is given, one video frame
# Longer than this, a word was stretched over speech the ASR did not hear.
_LONG_WORD_SECONDS, _LONG_LETTER_SECONDS, MAX_WORD_SECONDS = 1.0, 0.1, 2.5

# What is left of a pause once it is cut: enough for the last consonant to die
# out and for the next attack to be heard.
KEEP_AFTER_SECONDS = 0.08
KEEP_BEFORE_SECONDS = 0.07
# Without a real silence to lean on, more is left and only long gaps are cut.
BLIND_KEEP_AFTER_SECONDS = 0.25
BLIND_KEEP_BEFORE_SECONDS = 0.12
MIN_BLIND_GAP_SECONDS = 0.9
MIN_REMOVED_SECONDS = 0.15
# The edit cannot keep more than this around a word (edl.MAX_*_ROLL_MS).
MAX_KEPT_AFTER_SECONDS = 0.4
MAX_KEPT_BEFORE_SECONDS = 0.25
_NEAR_SECONDS = 0.7


def frame_levels(samples: Sequence[int]) -> array:
    """RMS level in dBFS of each 10 ms of 16-bit mono sound."""
    levels = array("f")
    for start in range(0, len(samples) - _FRAME + 1, _FRAME):
        frame = samples[start:start + _FRAME]
        power = sum(map(mul, frame, frame)) / _FRAME
        levels.append(10 * math.log10(power / 32768.0**2) if power > 0 else _FLOOR_DB)
    return levels


def _levels_of_file(path: str) -> array:
    levels, chunk = array("f"), 60 * SAMPLE_RATE
    with open(path, "rb") as stream:
        while data := stream.read(2 * chunk):
            samples = array("h")
            samples.frombytes(data[:len(data) - len(data) % 2])
            if sys.byteorder == "big":
                samples.byteswap()
            levels.extend(frame_levels(samples))
    return levels


async def sound_levels(source: str, *, workdir: str) -> array | None:
    """The level of the whole source, every 10 ms. None when it has no readable
    sound: the word clock is then all there is."""
    descriptor, raw_path = tempfile.mkstemp(suffix=".s16", prefix="voice_", dir=workdir)
    os.close(descriptor)
    try:
        code, _, _ = await _run([
            get_settings().ffmpeg_bin, "-hide_banner", "-loglevel", "error", "-y", "-i", source,
            "-vn", "-ac", "1", "-ar", str(SAMPLE_RATE), "-f", "s16le", "-acodec", "pcm_s16le",
            raw_path,
        ])
        if code != 0:
            return None
        return await asyncio.to_thread(_levels_of_file, raw_path) or None
    except (FFmpegError, OSError):
        return None
    finally:
        try:
            os.remove(raw_path)
        except OSError:
            pass


def quiet_runs(levels: Sequence[float]) -> list[tuple[float, float]]:
    """Every silence of the source, in seconds."""
    voices = []
    for start in range(0, len(levels), _VOICE_STEP):
        around = sorted(levels[
            max(0, start - _VOICE_CONTEXT):start + _VOICE_STEP + _VOICE_CONTEXT
        ])
        voices.append(around[int(_VOICE_PERCENTILE * (len(around) - 1))])
    runs: list[tuple[float, float]] = []

    def close(first: int, end: int) -> None:
        if (end - first) / FRAMES_PER_SECOND >= MIN_QUIET_SECONDS:
            runs.append((first / FRAMES_PER_SECOND, end / FRAMES_PER_SECOND))

    first: int | None = None
    loud = 0
    for index, level in enumerate(levels):
        if level < voices[index // _VOICE_STEP] - QUIET_DROP_DB:
            first = index if first is None else first
            loud = 0
        elif first is not None:
            loud += 1
            if loud > _CLICK_FRAMES:
                close(first, index - loud + 1)
                first, loud = None, 0
    if first is not None:
        close(first, len(levels) - loud)
    return runs


def _time_every_word(words: list[TranscriptWord]) -> None:
    """An ASR can time a word at zero, on the instant its neighbour starts: no cut
    can then tell the two apart. It takes one frame of the longer one."""
    for index, word in enumerate(words):
        if word.end - word.start > 0.002:
            continue
        previous = words[index - 1] if index else None
        following = words[index + 1] if index + 1 < len(words) else None
        room = following.start - word.start if following else _NO_TIME_SECONDS
        if room >= _NO_TIME_SECONDS:
            words[index] = replace(word, end=word.start + _NO_TIME_SECONDS)
        elif following.end - following.start >= (previous.end - previous.start if previous else 0):
            words[index] = replace(word, end=word.start + _NO_TIME_SECONDS)
            words[index + 1] = replace(
                following, start=min(following.end, word.start + _NO_TIME_SECONDS)
            )
        else:
            start = max(previous.start, word.end - _NO_TIME_SECONDS)
            words[index] = replace(word, start=start)
            words[index - 1] = replace(previous, end=min(previous.end, start))


def _shorten_stretched_words(words: list[TranscriptWord]) -> None:
    """Where the ASR loses people it can stretch the last word it heard until the
    next one: "revenus." stayed 13 s on screen while others talked. What is taken
    back shows as what it is, speech without words. Measured on 16,000 words, one in
    a thousand really lasts more than 1.2 to 1.5 s."""
    for index, word in enumerate(words):
        text = word.word.strip()
        longest = min(MAX_WORD_SECONDS, _LONG_WORD_SECONDS + _LONG_LETTER_SECONDS * len(text))
        if word.end - word.start <= longest:
            continue
        before = word.start - words[index - 1].end if index else math.inf
        after = words[index + 1].start - word.end if index + 1 < len(words) else math.inf
        # It goes with the sentence it closes, or with the closer of its neighbours.
        if after < before and text[-1:] not in ".,!?…:;":
            words[index] = replace(word, start=word.end - longest)
        else:
            words[index] = replace(word, end=word.start + longest)


def settle_words(transcript: Transcript, quiet: Sequence[tuple[float, float]]) -> Transcript:
    """The same words without the silence their clock swallowed: "dans" lasting
    1.7 s is 1.3 s of silence, then "dans". A word is never lengthened, moved
    past its neighbours, nor cut to nothing; one timed at zero gets a frame, one
    that lasts longer than anybody speaks is cut short."""
    words = list(transcript.words)
    _time_every_word(words)
    starts = [word.start for word in words]
    for silence_start, silence_end in quiet:
        index = bisect_right(starts, silence_end) - 1
        while index >= 0 and words[index].end > silence_start:
            word = words[index]
            inside = max(silence_start, word.start), min(silence_end, word.end)
            before, after = inside[0] - word.start, word.end - inside[1]
            if inside[1] - inside[0] >= MIN_GLUED_SECONDS and (
                max(before, after) >= MIN_WORD_SECONDS
            ):
                words[index] = (
                    replace(word, start=inside[1]) if after >= before
                    else replace(word, end=inside[0])
                )
            index -= 1
    _shorten_stretched_words(words)
    return replace(transcript, words=words)


def removable_pauses(
    transcript: Transcript, quiet: Sequence[tuple[float, float]] | None
) -> dict[int, tuple[float, float]]:
    """What can be cut after each word without touching a voice: word index to
    (from, to) in source seconds, what is worth keeping of the pause left out.

    Everything between two words goes, words the ASR could not hear included:
    nobody can caption them."""
    pauses: dict[int, tuple[float, float]] = {}
    ends = [silence[1] for silence in quiet or ()]
    for index, (word, following) in enumerate(zip(
        transcript.words, transcript.words[1:], strict=False
    )):
        gap_start, gap_end = word.end, following.start
        if gap_end - gap_start < MIN_REMOVED_SECONDS:
            continue
        inside = []
        for silence in (quiet or ())[bisect_right(ends, gap_start):]:
            if silence[0] >= gap_end:
                break
            inside.append(silence)
        if not inside and gap_end - gap_start < MIN_BLIND_GAP_SECONDS:
            continue
        start, end = gap_start + BLIND_KEEP_AFTER_SECONDS, gap_end - BLIND_KEEP_BEFORE_SECONDS
        if inside and inside[0][0] <= gap_start + _NEAR_SECONDS:
            start = inside[0][0] + KEEP_AFTER_SECONDS
        if inside and inside[-1][1] >= gap_end - _NEAR_SECONDS:
            end = inside[-1][1] - KEEP_BEFORE_SECONDS
        start = min(max(start, gap_start), gap_start + MAX_KEPT_AFTER_SECONDS)
        end = max(min(end, gap_end), gap_end - MAX_KEPT_BEFORE_SECONDS)
        if end - start >= MIN_REMOVED_SECONDS:
            pauses[index] = (round(start, 3), round(end, 3))
    return pauses
