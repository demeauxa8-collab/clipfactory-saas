"""The sound track: the sounds under the voice, then one loudness for every clip."""

from __future__ import annotations

import math
import os
from array import array
from collections.abc import Sequence
from itertools import pairwise
from pathlib import Path

from ..audio_assets import shipped_sfx_pack
from ..ffmpeg import (
    LOUDNORM_TARGET_I,
    LOUDNORM_TARGET_TP,
    FFmpegError,
    _run,
    parse_loudnorm_measurement,
    time_limit,
)
from .timeline import Sound
from .voice import RATE, Samples, decibels, decode, power

# Phones and apps turn every video to about this loudness. The peaks leave room for AAC.
TARGET_LUFS, CEILING_DB = LOUDNORM_TARGET_I, LOUDNORM_TARGET_TP
_CLOSE_ENOUGH_LU = 0.3
# Sounds are given their level for a voice recorded this low. It is the level of the first
# episode they were chosen on; another one is brought to it, by the numbers.
_MIX_VOICE_LUFS = -26.0

# How far the music stays under a voice that speaks, at every moment.
MUSIC_UNDER_VOICE_DB = 14.0
_BLOCK = RATE // 100
_MURMUR_DB, _OVER_ROOM_DB, _INAUDIBLE = 45.0, 8.0, 1e-9
_PAUSE_BLOCKS, _MOMENT_BLOCKS = 45, 20
# For each hundredth of a second: 8 dB down takes 0.08 s, and 8 dB back 0.35 s.
_GOES_DOWN_DB, _COMES_BACK_DB = 1.0, 0.23
_LOOP_MELT_MS, _DEAD_STOP_MS, _RETURN_MS = 30, 5, 40

# Under this, there is nothing to bring up: a clip of silence stays a clip of silence.
_NOTHING_LUFS = -60.0
_MOST_GAIN_DB = 40.0


def add(track: Samples, sound: Samples, frame: int, gain_db: float) -> None:
    """Lays a sound over the track from one frame on. What goes past the end is lost."""
    gain = 10 ** (gain_db / 20)
    start = 2 * max(0, frame)
    part = sound[2 * max(0, -frame):][:max(0, len(track) - start)]
    track[start:start + len(part)] = array(
        "f", [a + b * gain for a, b in zip(track[start:start + len(part)], part, strict=True)])


async def lay_sounds(
    track: Samples, sounds: Sequence[Sound], *, voice_lufs: float, workdir: str, ffmpeg_bin: str,
) -> None:
    """Places the short sounds. Their level counts from the voice: the same number gives the
    same balance whether the episode was recorded loud or low."""
    pack, read = shipped_sfx_pack(), {}
    shift = voice_lufs - _MIX_VOICE_LUFS if voice_lufs > _NOTHING_LUFS else 0.0
    for sound in sounds:
        which = sound.kind, sound.lasts_ms
        if which not in read:
            asset = pack.resolve(sound.kind)
            seconds, through = asset.asset.duration_seconds, ""
            if sound.lasts_ms:
                faster = seconds * 1000 / sound.lasts_ms
                through = f"aresample={RATE},asetrate={round(RATE * faster)},aresample={RATE}"
                seconds = max(seconds, sound.lasts_ms / 1000)
            read[which] = await decode(
                str(asset.path), start_s=0.0, seconds=seconds, workdir=workdir,
                ffmpeg_bin=ffmpeg_bin, through=through)
        add(track, read[which], round(sound.at_ms * RATE / 1000), sound.gain_db + shift)


# --- music ----------------------------------------------------------------------


def looped(music: Samples, frames: int) -> Samples:
    """The music for as long as the clip lasts, its end melted into its beginning."""
    long = len(music) // 2
    if long >= frames or not long:
        return music[:2 * frames]
    melt = min(_LOOP_MELT_MS * RATE // 1000, long // 4)
    start, end = music[:2 * melt], music[2 * (long - melt):]
    seam = array("f", [a * (1 - (n // 2) / melt) + b * (n // 2) / melt
                       for n, (a, b) in enumerate(zip(end, start, strict=True))])
    turn = music[2 * melt:2 * (long - melt)] + seam
    out = music[:2 * (long - melt)] + seam
    while len(out) < 2 * frames:
        out += turn
    return out[:2 * frames]


def _levels(samples: Samples, size: int = 2 * _BLOCK) -> list[float]:
    """The power of each hundredth of a second."""
    return [power(samples[n:n + size]) for n in range(0, len(samples), size)]


def ride(
    voice: Samples, music: Samples, *, room_db: float, gain_db: float, duck_db: float,
) -> list[float]:
    """The gain of the music on each hundredth of a second, in decibels.

    It goes down a little before somebody speaks, stays down between two words, and comes back
    slowly. While they speak it is never closer than ``MUSIC_UNDER_VOICE_DB`` to the voice as
    it is at that moment, not on average: a murmur is not covered.
    """
    spoken, played = _levels(voice), _levels(music)
    count, audible = len(spoken), [value for value in played if value > _INAUDIBLE]
    if not audible:
        return [0.0] * count
    # Where the energy is, however little of the clip is spoken.
    loud = decibels(sum(value * value for value in spoken) / max(_INAUDIBLE, sum(spoken)))
    # A word is louder than the room it is said in, down to a murmur.
    floor = 10 ** (max(loud - _MURMUR_DB, min(loud - 20, room_db + _OVER_ROOM_DB)) / 10)
    said = [value > max(floor, _INAUDIBLE) for value in spoken]
    words = [value for value, word in zip(spoken, said, strict=True) if word]
    base = gain_db - decibels(sum(audible) / len(audible))
    base += decibels(sum(words) / len(words)) if words else _MIX_VOICE_LUFS
    level = [base] * count
    last = -count
    for n in (n for n, word in enumerate(said) if word):
        # What is between two words is still speech, unless it is a real silence.
        first = last + 1 if n - last <= _PAUSE_BLOCKS else n
        level[first:n] = [base + duck_db] * (n - first)
        around = slice(max(0, n - _MOMENT_BLOCKS), n + _MOMENT_BLOCKS + 1)
        here, under = (sum(part[around]) / len(part[around]) for part in (spoken, played))
        level[n] = min(base + duck_db, decibels(here) - decibels(under) - MUSIC_UNDER_VOICE_DB)
        last = n
    for n in range(1, count):
        level[n] = min(level[n], level[n - 1] + _COMES_BACK_DB)
    for n in range(count - 2, -1, -1):
        level[n] = min(level[n], level[n + 1] + _GOES_DOWN_DB)
    return level


def lay_music(
    track: Samples, music: Samples, *, room_db: float, gain_db: float, duck_db: float,
    silences: Sequence[tuple[int, int]],
) -> None:
    """Puts the bed under ``track``, which holds the voice and nothing else yet.
    ``silences`` are in frames of sound: it stops dead at the first, and is back at the second."""
    frames = len(track) // 2
    bed = looped(music, frames)
    bed += array("f", bytes(8 * (frames - len(bed) // 2)))
    gains = [10 ** (value / 20) for value in ride(
        track, bed, room_db=room_db, gain_db=gain_db, duck_db=duck_db)]
    for start, end in [(0, 0), *silences, (frames, frames)]:
        _hush(bed, min(frames, start), min(frames, end))
    size = 2 * _BLOCK
    for n, (now, then) in enumerate(pairwise([*gains, gains[-1]])):
        part, under = track[n * size:(n + 1) * size], bed[n * size:(n + 1) * size]
        step = (then - now) / size
        track[n * size:n * size + len(part)] = array(
            "f", [a + b * (now + step * k)
                  for k, (a, b) in enumerate(zip(part, under, strict=True))])


def _hush(bed: Samples, start: int, end: int) -> None:
    """Nothing at all from ``start`` to ``end``: a dead stop, and a soft return."""
    stop, back = _DEAD_STOP_MS * RATE // 1000, _RETURN_MS * RATE // 1000
    for n in range(max(0, start - stop), start):
        share = (start - n) / stop
        bed[2 * n] *= share
        bed[2 * n + 1] *= share
    if end > start:
        bed[2 * start:2 * end] = array("f", bytes(8 * (end - start)))
    for n in range(end, min(len(bed) // 2, end + back)):
        share = (n - end) / back
        bed[2 * n] *= share
        bed[2 * n + 1] *= share


async def loudness(path: str, *, raw: bool, seconds: float, ffmpeg_bin: str) -> tuple[float, float]:
    """Loudness (LUFS) and true peak (dB) of a file."""
    head = ["-f", "f32le", "-ar", str(RATE), "-ac", "2"] if raw else []
    code, _, errors = await _run([
        ffmpeg_bin, "-hide_banner", "-nostats", "-nostdin", *head, "-i", path, "-map", "0:a:0",
        "-af", f"loudnorm=I={TARGET_LUFS}:TP={CEILING_DB}:print_format=json", "-f", "null", "-",
    ], what="loudness", timeout_seconds=time_limit(seconds, base=60.0, per_second=5.0))
    if code != 0:
        raise FFmpegError(f"loudness failed (rc={code}): {errors.strip()[-300:]}")
    measured = parse_loudnorm_measurement(errors)
    return (measured.input_i, measured.input_tp) if measured else (-math.inf, -math.inf)


async def master(track: Samples, *, workdir: str, ffmpeg_bin: str) -> tuple[str, float]:
    """Brings the whole track to the loudness of a clip: one gain, and a limiter for what
    sticks out. The gain never moves inside the clip, so a silence stays a silence.

    Returns a WAV and its measured loudness."""
    raw, out = os.path.join(workdir, "mix.f32"), os.path.join(workdir, "mix.wav")
    Path(raw).write_bytes(track.tobytes())
    seconds = len(track) / 2 / RATE
    level, _ = await loudness(raw, raw=True, seconds=seconds, ffmpeg_bin=ffmpeg_bin)
    gain, reached = 0.0, level
    for _ in range(4):
        if reached > _NOTHING_LUFS:
            gain = min(_MOST_GAIN_DB, gain + TARGET_LUFS - reached)
        # Peaks between two samples are only seen by looking between them.
        code, _, errors = await _run([
            ffmpeg_bin, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
            "-f", "f32le", "-ar", str(RATE), "-ac", "2", "-i", raw, "-af",
            f"volume={gain:.3f}dB:precision=float,aresample={4 * RATE},"
            f"alimiter=limit={10 ** (CEILING_DB / 20):.4f}:attack=3:release=60:level=disabled"
            f":latency=enabled,aresample={RATE}",
            "-c:a", "pcm_s24le", out,
        ], what="mix", timeout_seconds=time_limit(seconds, base=60.0, per_second=5.0))
        if code != 0:
            raise FFmpegError(f"mix failed (rc={code}): {errors.strip()[-300:]}")
        reached, _ = await loudness(out, raw=False, seconds=seconds, ffmpeg_bin=ffmpeg_bin)
        if reached <= _NOTHING_LUFS or abs(reached - TARGET_LUFS) <= _CLOSE_ENOUGH_LU:
            break
    os.unlink(raw)
    return out, reached
