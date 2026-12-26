"""How each shot enters its first word: never eat the first syllable.

ASR word clocks are coarse at word joins: on the reference whisper-1 job 83.5%
of the inter-word gaps are exactly 0 s, so the previous word "ends" where the
next one "starts" and a cut placed there has no lead at all (lead_ms = 0 was
measured on delivered clips). When the ASR start is late, the first syllable is
clipped.

Two rules, in order:

1. **Silence available** — the ASR gap to the previous word is at least
   ``MIN_LEAD_MS``: keep a lead of at least 80 ms, inside that gap only.
2. **No usable gap** — look at the audio itself. In a short window before the
   ASR start, find the energy valley between the previous word and the first
   word, and start the shot there. A valley is accepted only if it is clearly
   below the first word's level and an attack follows it; otherwise the ASR
   start is kept (the pre-existing behaviour) and the reason is recorded.

The previous word's tail is never kept: rule 1 stays inside measured silence,
and rule 2 starts at the acoustic minimum between the two words, never earlier,
and never more than ``MAX_ONSET_ADVANCE_MS`` before the ASR start nor inside
the first ``1 - PREVIOUS_WORD_TAIL_SHARE`` of the previous word.

Every decision is deterministic and reported per shot in the clip manifest. No
second produced by a language model is involved: the inputs are ASR word clocks
and the decoded source audio.
"""

from __future__ import annotations

import math
import os
import sys
import tempfile
from array import array
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from ..models import MontageSegment, Transcript
from ..settings import get_settings
from .ffmpeg import FFmpegError, _run, stretch_of_sound, time_limit

MIN_LEAD_MS = 80
MAX_LEAD_MS = 250  # edl.MAX_PRE_ROLL_MS
MAX_ONSET_ADVANCE_MS = 120
# Only the last 40% of the previous word may be searched for the valley.
PREVIOUS_WORD_TAIL_SHARE = 0.4

SAMPLE_RATE = 16_000
FRAME_MS = 10.0
HOP_MS = 2.5
WINDOW_BEFORE_MS = 250
WINDOW_AFTER_MS = 200
BODY_MS = 150  # the first word's attack/body, used as its reference level
VALLEY_DEPTH_DB = 12.0  # the valley must sit this far below the first word
NEAR_MINIMUM_DB = 2.0  # frames this close to the minimum count as the valley
ATTACK_RISE_DB = 9.0  # ...and the level must rise this much right after it
ATTACK_WINDOW_MS = 80
SILENT_WORD_DB = -55.0  # a "word" quieter than this cannot anchor anything
_FLOOR_DB = -120.0

LeadMethod = Literal["silence", "acoustic_onset", "asr", "black_guard"]


@dataclass(frozen=True)
class LeadDecision:
    """How one shot starts. ``onset_ms`` (absolute source ms) replaces the
    pre-roll when the audio proves the ASR start is late."""

    method: LeadMethod
    pre_roll_ms: int
    onset_ms: int | None
    gap_ms: int
    lead_ms: int
    reason: str = ""


def segment_word_range(transcript: Transcript, segment: MontageSegment) -> tuple[int, int] | None:
    """First and last complete, non-empty words inside a segment window.

    Shared with ``clip_render.prepare_candidate_edit`` so both agree on which
    word opens the shot.
    """
    ids = [
        i for i, word in enumerate(transcript.words)
        if word.start >= segment.start - 0.001 and word.end <= segment.end + 0.001
        and word.word.strip()
    ]
    return (ids[0], ids[-1]) if ids else None


def frame_levels_db(
    samples: Sequence[int],
    *,
    sample_rate: int = SAMPLE_RATE,
    frame_ms: float = FRAME_MS,
    hop_ms: float = HOP_MS,
) -> list[tuple[float, float]]:
    """(frame centre in seconds, RMS level in dBFS) over 16-bit PCM samples."""
    frame = max(1, round(sample_rate * frame_ms / 1000))
    hop = max(1, round(sample_rate * hop_ms / 1000))
    levels: list[tuple[float, float]] = []
    for start in range(0, max(0, len(samples) - frame + 1), hop):
        chunk = samples[start:start + frame]
        mean_square = sum(value * value for value in chunk) / frame
        db = 10 * math.log10(mean_square / (32768.0 ** 2)) if mean_square > 0 else _FLOOR_DB
        levels.append(((start + frame / 2) / sample_rate, max(_FLOOR_DB, db)))
    return levels


def find_acoustic_onset(
    levels: Sequence[tuple[float, float]],
    *,
    asr_start_s: float,
    lower_bound_s: float,
    frame_ms: float = FRAME_MS,
) -> tuple[float | None, str]:
    """Where the first word really starts, on window-relative seconds.

    Returns (onset, reason). ``onset`` is None when the audio gives no safe
    answer; the caller then keeps the ASR start.
    """
    body = [db for t, db in levels if asr_start_s <= t <= asr_start_s + BODY_MS / 1000]
    if not body:
        return None, "no_audio_after_asr_start"
    peak = max(body)
    if peak < SILENT_WORD_DB:
        return None, "first_word_too_quiet"
    at_start = min(levels, key=lambda item: abs(item[0] - asr_start_s))[1]
    if at_start <= peak - VALLEY_DEPTH_DB:
        # Already quiet at the ASR start: the attack comes after it, nothing
        # of the word is lost by starting there.
        return None, "asr_start_already_quiet"
    search = [(t, db) for t, db in levels if lower_bound_s <= t <= asr_start_s]
    if not search:
        return None, "no_room_before_asr_start"
    minimum = min(db for _t, db in search)
    if peak - minimum < VALLEY_DEPTH_DB:
        return None, "no_clear_valley"
    valley_t, valley_db = max(
        ((t, db) for t, db in search if db <= minimum + NEAR_MINIMUM_DB), key=lambda item: item[0]
    )
    after = [db for t, db in levels if valley_t < t <= valley_t + ATTACK_WINDOW_MS / 1000]
    if not after or max(after) - valley_db < ATTACK_RISE_DB:
        return None, "no_attack_after_valley"
    onset = max(lower_bound_s, valley_t - frame_ms / 2000)
    if asr_start_s - onset < 0.005:
        return None, "asr_start_is_the_onset"
    return onset, "valley"


async def _decode_pcm(source: str, *, start_s: float, duration_s: float, workdir: str) -> array:
    settings = get_settings()
    descriptor, raw_path = tempfile.mkstemp(suffix=".s16", prefix="onset_", dir=workdir)
    os.close(descriptor)
    try:
        code, _, err = await _run([
            settings.ffmpeg_bin, "-hide_banner", "-loglevel", "error", "-y",
            *stretch_of_sound(
                source, start=max(0.0, start_s), seconds=duration_s, rate=SAMPLE_RATE),
            "-ac", "1", "-ar", str(SAMPLE_RATE), "-f", "s16le", "-acodec", "pcm_s16le", raw_path,
        ], what="word onset decode",
            timeout_seconds=time_limit(duration_s, base=60.0, per_second=15.0))
        if code != 0:
            raise FFmpegError(f"onset audio decode failed: {err.strip()[-300:]}")
        samples = array("h")
        with open(raw_path, "rb") as stream:
            samples.frombytes(stream.read())
        if sys.byteorder == "big":
            samples.byteswap()
        return samples
    finally:
        try:
            os.remove(raw_path)
        except OSError:
            pass


async def decide_leads(
    *,
    source: str,
    transcript: Transcript,
    segments: Sequence[MontageSegment],
    guarded_segments: frozenset[int] = frozenset(),
    workdir: str,
) -> list[LeadDecision]:
    """One LeadDecision per segment, in order. Never raises on audio problems."""
    decisions: list[LeadDecision] = []
    words = transcript.words
    for index, segment in enumerate(segments):
        bounds = segment_word_range(transcript, segment)
        if bounds is None:
            decisions.append(LeadDecision("asr", 0, None, 0, 0, "no_complete_words"))
            continue
        first = words[bounds[0]]
        previous = words[bounds[0] - 1] if bounds[0] > 0 else None
        window_lead = max(0, round((first.start - segment.start) * 1000))
        gap = round((first.start - (previous.end if previous else 0.0)) * 1000)
        if index in guarded_segments:
            # The black-frame guard already chose this start; keep it.
            pre = min(MAX_LEAD_MS, window_lead)
            decisions.append(LeadDecision("black_guard", pre, None, gap, min(pre, max(gap, 0))))
            continue
        if gap >= MIN_LEAD_MS:
            pre = min(MAX_LEAD_MS, gap, max(MIN_LEAD_MS, window_lead))
            decisions.append(LeadDecision("silence", pre, None, gap, pre))
            continue
        fallback_pre = min(MAX_LEAD_MS, window_lead, max(gap, 0))
        if previous is None:
            decisions.append(LeadDecision("asr", fallback_pre, None, gap, fallback_pre,
                                          "no_previous_word"))
            continue
        window_start = max(0.0, first.start - WINDOW_BEFORE_MS / 1000)
        lower_bound = max(
            previous.start + (1 - PREVIOUS_WORD_TAIL_SHARE) * (previous.end - previous.start),
            first.start - MAX_ONSET_ADVANCE_MS / 1000,
            window_start,
        )
        try:
            samples = await _decode_pcm(
                source,
                start_s=window_start,
                duration_s=(first.start - window_start) + WINDOW_AFTER_MS / 1000,
                workdir=workdir,
            )
        except (FFmpegError, OSError) as exc:
            decisions.append(LeadDecision("asr", fallback_pre, None, gap, fallback_pre,
                                          f"audio_unreadable:{type(exc).__name__}"))
            continue
        onset, reason = find_acoustic_onset(
            frame_levels_db(samples),
            asr_start_s=first.start - window_start,
            lower_bound_s=lower_bound - window_start,
        )
        if onset is None:
            decisions.append(LeadDecision("asr", fallback_pre, None, gap, fallback_pre, reason))
            continue
        onset_ms = round((window_start + onset) * 1000)
        lead = round(first.start * 1000) - onset_ms
        decisions.append(LeadDecision("acoustic_onset", 0, onset_ms, gap, lead, reason))
    return decisions


# --- transcript holes ---------------------------------------------------------

HOLE_GAP_SECONDS = 1.5  # only a gap this long after a cut can hide speech
SPEECH_AFTER_SKIP_SECONDS = 0.15  # the last word's own decay
SPEECH_AFTER_WINDOW_SECONDS = 0.6
SPEECH_AFTER_DROP_DB = 15.0


async def speech_continues_after(
    source: str, *, last_word_start: float, last_word_end: float, workdir: str
) -> tuple[bool | None, str]:
    """Is the audio still talking right after the transcript's last word?

    A long ASR gap can be a pause or untranscribed speech (October reference:
    7 s without a word after "autres.", and the judge heard the clip cut). The
    median level just after the word is compared to the word itself: within
    15 dB means speech goes on. None when the audio cannot tell.
    """
    window_start = max(0.0, last_word_start)
    try:
        samples = await _decode_pcm(
            source,
            start_s=window_start,
            duration_s=(last_word_end - window_start) + SPEECH_AFTER_WINDOW_SECONDS,
            workdir=workdir,
        )
    except (FFmpegError, OSError) as exc:
        return None, f"audio_unreadable:{type(exc).__name__}"
    levels = frame_levels_db(samples)
    end = last_word_end - window_start
    word = [db for t, db in levels if t <= end]
    after = sorted(
        db for t, db in levels
        if end + SPEECH_AFTER_SKIP_SECONDS <= t <= end + SPEECH_AFTER_WINDOW_SECONDS
    )
    if not word or not after:
        return None, "no_audio"
    reference = max(word)
    if reference < SILENT_WORD_DB:
        return None, "last_word_too_quiet"
    median = after[len(after) // 2]
    return median > reference - SPEECH_AFTER_DROP_DB, f"after={median:.1f}dB word={reference:.1f}dB"


# --- natural pause after a sentence end -----------------------------------------

END_PAUSE_DROP_DB = 18.0
END_PAUSE_MIN_MS = 100
END_PAUSE_SEARCH_MS = 350


def find_end_pause(
    levels: Sequence[tuple[float, float]], *, word_start_s: float, word_end_s: float
) -> int | None:
    """Offset (ms after the ASR word end) where a >= 100 ms pause begins.

    A pause is a run of frames >= 18 dB below the last word's peak. Measured on
    the reference source, only 22% of sentence ends have one: a speaker who
    goes straight on makes a grammatically complete ending sound cut off.
    """
    word = [db for t, db in levels if word_start_s <= t <= word_end_s]
    if not word or len(levels) < 2:
        return None
    reference = max(word)
    hop = levels[1][0] - levels[0][0]
    need = max(1, round(END_PAUSE_MIN_MS / 1000 / hop))
    run = 0
    for t, db in levels:
        if t < word_end_s - 0.03 or t > word_end_s + END_PAUSE_SEARCH_MS / 1000:
            continue
        run = run + 1 if db <= reference - END_PAUSE_DROP_DB else 0
        if run >= need:
            return max(0, round((t - (need - 1) * hop - word_end_s) * 1000))
    return None


async def pause_after_word(
    source: str, *, word_start: float, word_end: float, workdir: str
) -> tuple[int | None, str]:
    """(pause start in ms after the word end, or None; reason) from the audio."""
    window_start = max(0.0, word_start - 0.05)
    try:
        samples = await _decode_pcm(
            source, start_s=window_start,
            duration_s=(word_end - window_start) + END_PAUSE_SEARCH_MS / 1000 + 0.15,
            workdir=workdir,
        )
    except (FFmpegError, OSError) as exc:
        return None, f"audio_unreadable:{type(exc).__name__}"
    pause = find_end_pause(
        frame_levels_db(samples),
        word_start_s=word_start - window_start,
        word_end_s=word_end - window_start,
    )
    return pause, "pause" if pause is not None else "speech_goes_on"
