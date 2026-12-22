"""Long sources: cut the ASR audio in measured silences, then rejoin exactly.

Hosted transcription refuses uploads above 25 MB (52 minutes of the 64 kbps
mono MP3 we send) and OpenRouter's upstream providers stop after 60 s of
processing. Above ``SINGLE_PASS_SECONDS`` the audio is sent in 20-25 minute
chunks:

1. each cut sits in the middle of a silence measured on the audio, looked for
   between 20 and 25 minutes after the previous cut;
2. neighbouring chunks share ``OVERLAP_SECONDS`` on each side of the cut;
3. at each joint both chunks transcribed the same words: they are aligned by
   TEXT and spliced on the matching word nearest the cut, so no word is doubled
   or lost even when the two passes disagree on its clock;
4. sentences are trimmed to the same splice, by text as well.
"""

from __future__ import annotations

import itertools
import math
import os
from array import array
from collections.abc import Sequence
from dataclasses import dataclass, replace

from ..models import Transcript, TranscriptSentence, TranscriptWord
from ..settings import get_settings
from .ffmpeg import FFmpegError, _run

# 30 minutes is the Starter cap: those sources keep the single request
# production already runs.
SINGLE_PASS_SECONDS = 30 * 60
CHUNK_MIN_SECONDS = 20 * 60
CHUNK_MAX_SECONDS = 25 * 60
OVERLAP_SECONDS = 6.0

SAMPLE_RATE = 16_000
FRAME_SECONDS = 0.02
# A silence is a stretch this long staying this far below the window's speech.
SILENCE_SPANS_SECONDS = (1.0, 0.6, 0.3)
SILENCE_DROP_DB = 20.0
FLOOR_DB = -96.0
# The same word, seen by two passes, cannot be further apart than this.
MAX_CLOCK_DISAGREEMENT_SECONDS = 1.5


@dataclass(frozen=True)
class Cut:
    at: float
    silence_seconds: float  # 0 when no silence was found: quietest point instead
    level_db: float


@dataclass(frozen=True)
class Chunk:
    start: float
    end: float


@dataclass(frozen=True)
class Joint:
    """How two chunks were rejoined, for the log."""

    cut: float
    method: str  # "aligned" or "clock"
    matched_words: int
    gap_seconds: float
    sentences: str  # "text" or "clock"


# --- where to cut -----------------------------------------------------------


def frame_levels(samples: Sequence[int]) -> list[float]:
    """RMS level (dBFS) of consecutive 20 ms frames of 16-bit PCM."""
    size = round(SAMPLE_RATE * FRAME_SECONDS)
    levels = []
    for start in range(0, len(samples) - size + 1, size):
        frame = samples[start:start + size]
        power = sum(sample * sample for sample in frame) / size
        levels.append(max(FLOOR_DB, 10 * math.log10(power / 32768**2)) if power else FLOOR_DB)
    return levels


def find_silence(levels: Sequence[float]) -> Cut:
    """The quietest place to cut, in seconds from the start of the window.

    Prefers a full second of silence, then 0.6 s, then 0.3 s. Speech level is
    the window's 75th percentile, so the test follows the recording's own
    volume. Without any silence (music bed), the quietest 0.3 s is used and
    ``silence_seconds`` is 0; the overlap still protects the words there.
    """
    if not levels:
        raise ValueError("no audio frames to search")
    speech = sorted(levels)[int(0.75 * (len(levels) - 1))]
    quiet = speech - SILENCE_DROP_DB
    best = Cut(0.0, 0.0, levels[0])
    for span in SILENCE_SPANS_SECONDS:
        width = min(len(levels), round(span / FRAME_SECONDS))
        peak, index = min(
            (max(levels[i:i + width]), i) for i in range(len(levels) - width + 1)
        )
        best = Cut((index + width / 2) * FRAME_SECONDS, 0.0, round(peak, 1))
        if peak <= quiet:
            return replace(best, silence_seconds=span)
    return best


async def _decode(path: str, start: float, seconds: float, out_path: str) -> array:
    # -ss after -i: decoded from the start, exact on an MP3 (its seek table is not).
    code, _, err = await _run([
        get_settings().ffmpeg_bin, "-hide_banner", "-loglevel", "error", "-y", "-i", path,
        "-ss", f"{start:.3f}", "-t", f"{seconds:.3f}",
        "-ac", "1", "-ar", str(SAMPLE_RATE), "-f", "s16le", out_path,
    ])
    if code != 0:
        raise FFmpegError(f"asr silence search failed: {err.strip()[-300:]}")
    samples = array("h")
    with open(out_path, "rb") as fh:
        samples.frombytes(fh.read())
    os.remove(out_path)
    return samples


async def plan_cuts(path: str, duration: float, workdir: str) -> list[Cut]:
    cuts: list[Cut] = []
    start = 0.0
    while duration - start > CHUNK_MAX_SECONDS:
        low = start + CHUNK_MIN_SECONDS
        # A last chunk shorter than the overlap would hold nothing of its own.
        high = min(start + CHUNK_MAX_SECONDS, duration - 2 * OVERLAP_SECONDS)
        samples = await _decode(path, low, high - low, os.path.join(workdir, "window.s16"))
        found = find_silence(frame_levels(samples))
        cuts.append(replace(found, at=round(low + found.at, 3)))
        start = cuts[-1].at
    return cuts


def chunks_for(cuts: Sequence[Cut], duration: float) -> list[Chunk]:
    edges = [0.0, *(cut.at for cut in cuts), duration]
    return [
        Chunk(max(0.0, a - OVERLAP_SECONDS), min(duration, b + OVERLAP_SECONDS))
        for a, b in itertools.pairwise(edges)
    ]


async def extract_chunk(path: str, chunk: Chunk, out_path: str) -> None:
    code, _, err = await _run([
        get_settings().ffmpeg_bin, "-hide_banner", "-loglevel", "error", "-y", "-i", path,
        "-ss", f"{chunk.start:.3f}", "-t", f"{chunk.end - chunk.start:.3f}",
        "-ac", "1", "-ar", str(SAMPLE_RATE), "-b:a", "64k", out_path,
    ])
    if code != 0:
        raise FFmpegError(f"asr chunk extraction failed: {err.strip()[-300:]}")


# --- rejoining --------------------------------------------------------------


def _chars(text: str) -> str:
    return "".join(ch for ch in text.casefold() if ch.isalnum())


def shifted(transcript: Transcript, offset: float) -> Transcript:
    """The chunk's transcript on the source's clock."""
    return replace(
        transcript,
        words=[replace(w, start=w.start + offset, end=w.end + offset)
               for w in transcript.words],
        sentences=[replace(s, start=s.start + offset, end=s.end + offset)
                   for s in transcript.sentences],
    )


def align_words(
    left: Sequence[TranscriptWord], right: Sequence[TranscriptWord],
) -> list[tuple[int, int]]:
    """Pairs of the same word heard by two passes, in order.

    Longest common subsequence on the text, where a pair scores a little less
    the further apart its clocks are: "oui oui oui" is matched occurrence by
    occurrence instead of shifted by one.
    """
    a, b = [_chars(w.word) for w in left], [_chars(w.word) for w in right]
    score = [[0.0] * (len(b) + 1) for _ in range(len(a) + 1)]

    def pair(i: int, j: int) -> float:
        apart = abs(left[i].start - right[j].start)
        if not a[i] or a[i] != b[j] or apart > MAX_CLOCK_DISAGREEMENT_SECONDS:
            return 0.0
        return 1.0 - 0.5 * apart / MAX_CLOCK_DISAGREEMENT_SECONDS

    for i in range(len(a) - 1, -1, -1):
        for j in range(len(b) - 1, -1, -1):
            value = pair(i, j)
            score[i][j] = max(score[i + 1][j], score[i][j + 1],
                              value + score[i + 1][j + 1] if value else 0.0)
    pairs, i, j = [], 0, 0
    while i < len(a) and j < len(b):
        value = pair(i, j)
        if value and score[i][j] == value + score[i + 1][j + 1]:
            pairs.append((i, j))
            i, j = i + 1, j + 1
        elif score[i][j] == score[i + 1][j]:
            i += 1
        else:
            j += 1
    return pairs


def splice_words(
    left: Sequence[TranscriptWord], right: Sequence[TranscriptWord], cut: float,
) -> tuple[int, int, int]:
    """(words kept from left, first word kept from right, words both heard).

    Both passes heard the overlap. The splice is the word they agree on whose
    end is nearest the cut: left up to and including it, right after it. With
    no common word (nobody speaks there), the cut itself decides.
    """
    low, high = cut - OVERLAP_SECONDS - 1.0, cut + OVERLAP_SECONDS + 1.0
    lefts = [i for i, w in enumerate(left) if w.end > low and w.start < high]
    rights = [j for j, w in enumerate(right) if w.end > low and w.start < high]
    pairs = align_words([left[i] for i in lefts], [right[j] for j in rights])
    if pairs:
        i, j = min(((lefts[a], rights[b]) for a, b in pairs),
                   key=lambda p: abs(left[p[0]].end - cut))
        return i + 1, j + 1, len(pairs)
    kept = sum((w.start + w.end) / 2 < cut for w in left)
    first = sum((w.start + w.end) / 2 < cut for w in right)
    return kept, first, 0


def _drop_tail(
    sentences: Sequence[TranscriptSentence], dropped: str,
) -> list[TranscriptSentence] | None:
    """Remove ``dropped`` (bare characters) from the end; None if it is not there."""
    out = list(sentences)
    while dropped:
        if not out:
            return None
        tokens = out[-1].text.split()
        while dropped and tokens:
            piece = _chars(tokens[-1])
            if not dropped.endswith(piece):
                return None
            dropped = dropped[:len(dropped) - len(piece)]
            tokens.pop()
        out[-1] = replace(out[-1], text=" ".join(tokens))
        if not tokens:
            out.pop()
    return out


def _drop_head(
    sentences: Sequence[TranscriptSentence], dropped: str,
) -> list[TranscriptSentence] | None:
    out = list(sentences)
    while dropped:
        if not out:
            return None
        tokens = out[0].text.split()
        while dropped and tokens:
            piece = _chars(tokens[0])
            if not dropped.startswith(piece):
                return None
            dropped = dropped[len(piece):]
            tokens.pop(0)
        out[0] = replace(out[0], text=" ".join(tokens))
        if not tokens:
            out.pop(0)
    return out


def join(left: Transcript, right: Transcript, cut: float) -> tuple[Transcript, Joint]:
    """Rejoin two overlapping transcripts already on the source's clock."""
    kept, first, matched = splice_words(left.words, right.words, cut)
    head, tail = left.words[:kept], right.words[first:]
    ends = head[-1].end if head else cut
    starts = tail[0].start if tail else cut

    lefts = _drop_tail(left.sentences, "".join(_chars(w.word) for w in left.words[kept:]))
    rights = _drop_head(right.sentences, "".join(_chars(w.word) for w in right.words[:first]))
    how = "text"
    if lefts is None or rights is None:
        # The segments do not spell the words: assign each to one side whole.
        how = "clock"
        middle = (ends + starts) / 2
        lefts = [s for s in left.sentences if (s.start + s.end) / 2 < middle]
        rights = [s for s in right.sentences if (s.start + s.end) / 2 >= middle]
    # A trimmed sentence ends (or starts) with the words it kept.
    if lefts and lefts[-1].end > ends > lefts[-1].start:
        lefts[-1] = replace(lefts[-1], end=ends)
    if rights and rights[0].start < starts < rights[0].end:
        rights[0] = replace(rights[0], start=starts)
    sentences = [*lefts, *rights]
    words = [*head, *tail]
    text = " ".join(s.text for s in sentences) or " ".join(w.word for w in words)
    joint = Joint(cut=cut, method="aligned" if matched else "clock", matched_words=matched,
                  gap_seconds=round(starts - ends, 3), sentences=how)
    return replace(left, text=text, words=words, sentences=sentences), joint
