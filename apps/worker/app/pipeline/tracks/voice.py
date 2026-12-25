"""The voice track: pieces of the source said one after the other, and the room between them.

A cut of the voice must not be heard. Its edge goes to the quietest spot nearby without moving
anything else, it fades over a few milliseconds, and a hole is filled with the room where the
voice was recorded: digital silence sounds like a broken phone.

Everything is arithmetic on samples, so a test can look at every one of them. The worker has
no NumPy: slices of arrays are copied, and only fades and gains are computed one by one.
"""

from __future__ import annotations

import asyncio
import math
import os
import tempfile
from array import array
from collections.abc import Sequence
from itertools import pairwise
from pathlib import Path

from ..ffmpeg import FFmpegError, _run, time_limit
from .timeline import VoicePiece

RATE = 48_000
# An edge may move this far. Not further: the next syllable starts there.
REACH_MS = 40
# Quiet is worth walking for, but not for nothing: decibels one millisecond must earn.
_PER_MS = 0.12
_WINDOW_MS = 5
_FADE_IN_MS, _FADE_OUT_MS = 6, 14
# When no quiet spot is near, a cut takes longer: this long when the voice is at its full level
# there, and less and less down to so many decibels under it.
_LONGEST_FADE_IN_MS, _LONGEST_FADE_OUT_MS = 20, 80
_STILL_SOUNDS_DB = 24
# What is decoded around a piece, for its edges to have somewhere to go.
_MARGIN_MS = 120
# The room is looked for this far around a piece of the voice. The longer the better, down
# to a breath between two words.
_ROOM_AROUND_MS, _ROOM_S, _ROOM_BLOCK_S = 20_000, (0.6, 0.3, 0.14), 0.02
_ROOM_CLEAN_DB = 6.0
_ROOM_RATE = 8_000
# A phone lets nothing low through, and nothing bright. Each slope twice: once is only a voice
# a little further away.
_TONES = {"phone": "highpass=f=380,highpass=f=380,lowpass=f=3100,lowpass=f=3100"}
# How loud the ear finds a sound (ITU-R BS.1770): a voice without its lows sounds louder than
# its level says.
_EAR = "highpass=f=38:width_type=q:width=0.5,highshelf=f=1500:gain=4:width_type=q:width=0.707"
# Under this level a silence is digital: nobody recorded that.
_NOBODY_THERE_DB = -84.0
_ROOM_UNDER_VOICE_DB = 30.0

Samples = array  # of floats, left and right in turn


def decibels(power: float) -> float:
    return 10 * math.log10(max(power, 1e-12))


def power(samples: Sequence[float]) -> float:
    return math.fsum(x * x for x in samples) / max(1, len(samples))


async def decode(
    source: str, *, start_s: float, seconds: float, workdir: str, ffmpeg_bin: str,
    rate: int = RATE, channels: int = 2, through: str = "",
) -> Samples:
    """A stretch of the sound of a file, ``through`` filters. Silence where the file has none."""
    descriptor, path = tempfile.mkstemp(suffix=".f32", prefix="sound-", dir=workdir)
    os.close(descriptor)
    skip, start = max(0.0, -start_s), max(0.0, start_s)
    samples = array("f")
    try:
        code, _, errors = await _run([
            ffmpeg_bin, "-hide_banner", "-loglevel", "error", "-y",
            "-ss", f"{start:.6f}", "-t", f"{seconds - skip:.6f}", "-i", source,
            "-map", "0:a:0", *(["-af", through] if through else []),
            "-ac", str(channels), "-ar", str(rate), "-f", "f32le", path,
        ], what="sound decode", timeout_seconds=time_limit(seconds, base=60.0, per_second=5.0))
        if code != 0:
            raise FFmpegError(f"sound decode failed (rc={code}): {errors.strip()[-300:]}")
        samples.frombytes(Path(path).read_bytes())
    finally:
        os.unlink(path)
    wanted = round(seconds * rate) * channels
    samples = array("f", bytes(4 * channels * round(skip * rate))) + samples
    samples = samples[:wanted]
    return samples + array("f", bytes(4 * (wanted - len(samples))))


def heard_as(weighted: Samples) -> float:
    """How loud a piece already weighted like the ear is: its blocks of 0.4 s, without those
    far under the others. One loud syllable does not speak for the sentence."""
    margin, step = 2 * _MARGIN_MS * RATE // 1000, 2 * RATE // 10
    said = weighted[margin:-margin] if len(weighted) >= 2 * margin + step else weighted
    tenths = [power(said[n:n + step]) for n in range(0, len(said) - step + 1, step)] or [0.0]
    blocks = [sum(part) / len(part) for part in (
        tenths[n:n + 4] for n in range(max(1, len(tenths) - 3)))]
    floor = sum(blocks) / len(blocks) / 10
    kept = [block for block in blocks if block >= floor]
    return decibels(sum(kept) / len(kept))


def quiet_edge(samples: Samples, frame: int, reach: int = REACH_MS * RATE // 1000) -> int:
    """The quietest place within ``reach`` frames of a cut; the nearest one when they are alike."""
    window, step = _WINDOW_MS * RATE // 1000, RATE // 1000
    first = max(0, frame - reach)
    last = min(len(samples) // 2, frame + reach)
    blocks = [power(samples[2 * a:2 * (a + step)]) for a in range(first, last - step + 1, step)]
    wide = window // step
    best, place = math.inf, frame
    for n in range(len(blocks) - wide + 1):
        middle = first + n * step + window // 2
        cost = decibels(sum(blocks[n:n + wide]) / wide) + _PER_MS * abs(middle - frame) / step
        if cost < best:
            best, place = cost, middle
    return place


def _ramp(frames: int) -> list[float]:
    """From nothing to full, soft at both ends."""
    return [0.5 - 0.5 * math.cos(math.pi * (n + 0.5) / frames) for n in range(frames)]


def room_loop(room: Samples, frames: int) -> Samples:
    """The room for as long as needed: played forwards, then backwards. Its ends always meet,
    so nothing beats at every turn."""
    pairs = len(room) // 2
    if not pairs:
        return array("f", bytes(8 * frames))
    back = array("f", bytes(4 * len(room)))
    back[0::2], back[1::2] = room[-2::-2], room[-1::-2]
    turns = math.ceil(frames / (2 * pairs))
    return ((room + back) * turns)[:2 * frames]


def assemble(
    pieces: Sequence[VoicePiece], sounds: Sequence[Samples], room: Samples, frames: int,
) -> Samples:
    """The whole track. ``sounds[n]`` holds ``pieces[n]`` with a margin on both sides."""
    track = room_loop(room, frames)
    margin = _MARGIN_MS * RATE // 1000
    joined = [_goes_on(a, b) for a, b in pairwise(pieces)]
    tails: list[tuple[int, Samples, float]] = []
    for n, (piece, sound) in enumerate(zip(pieces, sounds, strict=True)):
        start, end = margin, len(sound) // 2 - margin
        # A sentence that goes on is not cut at all.
        opens, closes = not (n and joined[n - 1]), not (n < len(joined) and joined[n])
        a = quiet_edge(sound, start) if opens else start
        b = quiet_edge(sound, end) if closes else end
        at = round(piece.at_ms * RATE / 1000) + a - start
        if at < 0:
            a, at = a - at, 0
        b = min(b, a + frames - at)
        if b <= a:
            continue
        gain = 10 ** (piece.gain_db / 20)
        cut = sound[2 * a:2 * b]
        if piece.gain_db:
            cut = array("f", [x * gain for x in cut])
        if opens:
            fade = _ramp(_fade(sound, a, _FADE_IN_MS, _LONGEST_FADE_IN_MS))
            for i, share in enumerate(fade[:(b - a) // 2]):
                for side in (2 * i, 2 * i + 1):
                    # What is already there leaves as the voice comes in.
                    cut[side] = cut[side] * share + track[2 * at + side] * (1 - share)
        if closes:
            tail = _fade(sound, b, _FADE_OUT_MS, _LONGEST_FADE_OUT_MS)
            if tail > _FADE_OUT_MS * RATE // 1000:
                # No quiet spot nearby: a laugh, a held vowel. Let it die, do not chop it.
                tails.append((at + b - a, sound[2 * b:2 * (b + tail)], gain))
            else:
                for i, share in enumerate(_ramp(tail)[:(b - a) // 2]):
                    for side in (2 * (b - a - 1 - i), 2 * (b - a - 1 - i) + 1):
                        cut[side] = cut[side] * share + track[2 * at + side] * (1 - share)
        track[2 * at:2 * at + len(cut)] = cut
    for at, sound, gain in tails:
        length = min(len(sound) // 2, frames - at)
        for i, share in enumerate(reversed(_ramp(len(sound) // 2))):
            if i >= length:
                break
            track[2 * (at + i)] += sound[2 * i] * share * gain
            track[2 * (at + i) + 1] += sound[2 * i + 1] * share * gain
    return track


def _fade(sound: Samples, edge: int, shortest_ms: int, longest_ms: int) -> int:
    """How long to fade at an edge, in frames: longer when the voice is cut while it sounds."""
    block, near = RATE // 100, _WINDOW_MS * RATE // 2000
    blocks = sorted(decibels(power(sound[2 * i:2 * (i + block)]))
                    for i in range(0, len(sound) // 2 - block + 1, block))
    spoken = blocks[int(0.9 * (len(blocks) - 1))]
    here = decibels(power(sound[2 * max(0, edge - near):2 * (edge + near)]))
    share = min(1.0, max(0.0, (here - spoken + _STILL_SOUNDS_DB) / (_STILL_SOUNDS_DB - 8)))
    return round((shortest_ms + share * (longest_ms - shortest_ms)) * RATE / 1000)


def _goes_on(piece: VoicePiece, after: VoicePiece) -> bool:
    return (abs(after.from_ms - piece.to_ms) <= 1 and abs(after.at_ms - piece.until_ms) <= 1
            and piece.gain_db == after.gain_db and piece.tone == after.tone)


def quietest(samples: Samples, *, rate: int = _ROOM_RATE) -> tuple[float, float] | None:
    """Where a mono sound is the room and nothing else: a start and a length, in seconds.
    None when nothing but digital silence is there."""
    block = round(_ROOM_BLOCK_S * rate)
    levels = [decibels(power(samples[a:a + block]))
              for a in range(0, len(samples) - block + 1, block)]
    found = []
    for seconds in _ROOM_S:
        need, best = round(seconds / _ROOM_BLOCK_S), None
        for n in range(len(levels) - need + 1):
            part = levels[n:n + need]
            if min(part) > _NOBODY_THERE_DB and (best is None or max(part) < best[0]):
                best = max(part), n * _ROOM_BLOCK_S, seconds
        if best:
            found.append(best)
    if not found:
        return None
    # The longest one, unless it holds a word that a shorter one does not.
    floor = min(loudest for loudest, _, _ in found)
    return next((place, seconds) for loudest, place, seconds in found
                if loudest <= floor + _ROOM_CLEAN_DB)


async def voice_track(
    pieces: Sequence[VoicePiece], *, source: str, frames: int, workdir: str, ffmpeg_bin: str,
    room_at: tuple[int, int] | None = None,
) -> tuple[Samples, float]:
    """The voice of the clip, ``frames`` long, left and right in turn, and how loud the room
    is behind it, in decibels: what is not louder than that is not a word. ``room_at`` is where
    to look for it, when only a part of the source is left."""
    async def one(piece: VoicePiece) -> Samples:
        async def heard(through: str = "") -> Samples:
            return await decode(
                source, start_s=(piece.from_ms - _MARGIN_MS) / 1000,
                seconds=(piece.to_ms - piece.from_ms + 2 * _MARGIN_MS) / 1000,
                workdir=workdir, ffmpeg_bin=ffmpeg_bin, through=through)

        if piece.tone is None:
            return await heard()
        tone = _TONES[piece.tone]
        sound, *ear = await asyncio.gather(heard(tone), heard(_EAR), heard(f"{tone},{_EAR}"))
        plain, changed = map(heard_as, ear)
        gain = 10 ** ((plain - changed) / 20)
        return array("f", [x * gain for x in sound])

    *sounds, room = await asyncio.gather(
        *map(one, pieces), _room(room_at or room_place(pieces), source=source, workdir=workdir,
                                 ffmpeg_bin=ffmpeg_bin))
    room_db = decibels(power(room))
    if room:
        # Music or a crowd all along: a loop of it would be heard as one. Keep it far behind.
        spoken = max(decibels(power(sound)) for sound in sounds)
        over = room_db - (spoken - _ROOM_UNDER_VOICE_DB)
        if over > 0:
            room = array("f", [x * 10 ** (-over / 20) for x in room])
    return await asyncio.to_thread(assemble, pieces, sounds, room, frames), room_db


def room_place(pieces: Sequence[VoicePiece]) -> tuple[int, int]:
    """Where the room is looked for, in milliseconds of the source: around the longest piece."""
    longest = max(pieces, key=lambda piece: piece.to_ms - piece.from_ms)
    start = max(0, longest.from_ms - _ROOM_AROUND_MS)
    return start, start + 2 * _ROOM_AROUND_MS + longest.to_ms - longest.from_ms


async def _room(
    place: tuple[int, int], *, source: str, workdir: str, ffmpeg_bin: str,
) -> Samples:
    """The room when nobody speaks: the quietest moment of a stretch of the source."""
    start, seconds = place[0] / 1000, (place[1] - place[0]) / 1000
    around = await decode(source, start_s=start, seconds=seconds, workdir=workdir,
                          ffmpeg_bin=ffmpeg_bin, rate=_ROOM_RATE, channels=1)
    found = quietest(around)
    if found is None:
        return array("f")
    place, seconds = found
    return await decode(source, start_s=start + place, seconds=seconds,
                        workdir=workdir, ffmpeg_bin=ffmpeg_bin)
