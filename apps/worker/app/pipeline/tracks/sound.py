"""The sound track: the sounds under the voice, then one loudness for every clip."""

from __future__ import annotations

import asyncio
import math
import os
from array import array
from collections.abc import Mapping, Sequence
from pathlib import Path

from ..audio_assets import shipped_sfx_pack
from ..ffmpeg import (
    LOUDNORM_TARGET_I,
    LOUDNORM_TARGET_TP,
    FFmpegError,
    _run,
    parse_loudnorm_measurement,
    time_limit,
    together,
)
from .timeline import Music, Sound
from .voice import RATE, Samples, decibels, decode, power

# Phones and apps turn every video to about this loudness. The peaks leave room for AAC.
TARGET_LUFS, CEILING_DB = LOUDNORM_TARGET_I, LOUDNORM_TARGET_TP
_CLOSE_ENOUGH_LU = 0.3
# Sounds are given their level for a voice recorded this low. It is the level of the first
# episode they were chosen on; another one is brought to it, by the numbers.
_MIX_VOICE_LUFS = -26.0

_BLOCK = RATE // 100
_MURMUR_DB, _OVER_ROOM_DB, _INAUDIBLE = 45.0, 8.0, 1e-9
_PAUSE_BLOCKS = 45
# For each hundredth of a second: the music steps aside in 0.08 s, before the word, and takes
# 0.25 s to come back after it.
_STEPS_ASIDE, _COMES_BACK = 0.125, 0.04
# A music that waits has no lows. Each slope twice: once still lets a kick through.
_THIN = "highpass=f=170,highpass=f=170"
# Two pieces of music meet over this long, just before the second one: its first beat is whole.
_MELT_MS = 10
_DEAD_STOP_MS, _RETURN_MS = 5, 40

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


def _levels(samples: Samples, size: int = 2 * _BLOCK) -> list[float]:
    """The power of each hundredth of a second."""
    return [power(samples[n:n + size]) for n in range(0, len(samples), size)]


def nobody_speaks(voice: Samples, *, room_db: float) -> list[float]:
    """For each hundredth of a second: 0 under a word, 1 when nobody speaks, and the way from one
    to the other. What is between two words is still speech, unless it is a real silence."""
    spoken = _levels(voice)
    # Where the energy is, however little of the clip is spoken.
    loud = decibels(sum(value * value for value in spoken) / max(_INAUDIBLE, sum(spoken)))
    # A word is louder than the room it is said in, down to a murmur.
    floor = 10 ** (max(loud - _MURMUR_DB, min(loud - 20, room_db + _OVER_ROOM_DB)) / 10)
    free, last = [1.0] * len(spoken), -len(spoken)
    for n in (n for n, value in enumerate(spoken) if value > max(floor, _INAUDIBLE)):
        first = last + 1 if n - last <= _PAUSE_BLOCKS else n
        free[first:n + 1] = [0.0] * (n + 1 - first)
        last = n
    for n in range(1, len(free)):
        free[n] = min(free[n], free[n - 1] + _COMES_BACK)
    for n in range(len(free) - 2, -1, -1):
        free[n] = min(free[n], free[n + 1] + _STEPS_ASIDE)
    return free


async def lay_music(
    track: Samples, music: Music, *, voice_lufs: float, room_db: float,
    silences: Sequence[tuple[int, int]], workdir: str, ffmpeg_bin: str,
) -> None:
    """Puts the music under ``track``, which holds the voice and nothing else yet.

    Its level is the one that was asked: what the ear finds loud in the file is brought so far
    under what it finds loud in the voice, and only moves where the voice stops or starts.
    ``silences`` are in frames of sound: nothing is heard of it there."""
    bins = {"workdir": workdir, "ffmpeg_bin": ffmpeg_bin}
    melt = _MELT_MS / 1000
    heard = await together(*(
        decode(music.file, start_s=piece.from_ms / 1000 - melt,
               seconds=(piece.to_ms - piece.from_ms) / 1000 + melt,
               through=_THIN if piece.thin else "", **bins) for piece in music.pieces))
    # The pieces that wait are one sound, and the ones that hit another: a loop that comes round
    # shorter than the first time is not louder for it.
    gains = {}
    for thin in {piece.thin for piece in music.pieces}:
        path = os.path.join(workdir, f"music-{thin}.f32")
        Path(path).write_bytes(b"".join(
            sound.tobytes() for sound, piece in zip(heard, music.pieces, strict=True)
            if piece.thin == thin))
        level, _ = await loudness(path, raw=True, seconds=len(track) / 2 / RATE,
                                  ffmpeg_bin=ffmpeg_bin)
        said = voice_lufs if voice_lufs > _NOTHING_LUFS else _MIX_VOICE_LUFS
        gains[thin] = said - level if level > _NOTHING_LUFS else 0.0
    await asyncio.to_thread(_mix, track, music, heard, gains, room_db, silences)


def _mix(
    track: Samples, music: Music, heard: Sequence[Samples], gains: Mapping[bool, float],
    room_db: float, silences: Sequence[tuple[int, int]],
) -> None:
    frames, melt = len(track) // 2, _MELT_MS * RATE // 1000
    free = nobody_speaks(track, room_db=room_db)
    bed = array("f", bytes(4 * len(track)))
    for piece, sound in zip(music.pieces, heard, strict=True):
        start = round(piece.at_ms * RATE / 1000) - melt
        # Nothing can come in before the clip: its first piece is whole from the first frame on.
        sound, start = sound[2 * max(0, -start):], max(0, start)
        sound = sound[:2 * max(0, frames - start)]
        if start:
            _fade(sound, 0, melt, rising=True)
        _fade(sound, len(sound) // 2 - melt, melt, rising=False)
        level = [
            10 ** ((gains[piece.thin] - piece.under_db
                    + (piece.under_db - piece.alone_db) * alone) / 20)
            for alone in (*free, free[-1])]
        for block in range(start // _BLOCK, math.ceil((start + len(sound) // 2) / _BLOCK)):
            first = max(start, block * _BLOCK)
            last = min(start + len(sound) // 2, (block + 1) * _BLOCK)
            now, step = level[block], (level[block + 1] - level[block]) / (2 * _BLOCK)
            shift = 2 * (first - block * _BLOCK)
            part = sound[2 * (first - start):2 * (last - start)]
            under = bed[2 * first:2 * last]
            bed[2 * first:2 * last] = array(
                "f", [a + b * (now + step * (k + shift))
                      for k, (a, b) in enumerate(zip(under, part, strict=True))])
    for start, end in silences:
        _hush(bed, min(frames, start), min(frames, end))
    track[:] = array("f", [a + b for a, b in zip(track, bed, strict=True)])


def _fade(sound: Samples, first: int, frames: int, *, rising: bool) -> None:
    """In or out over so many frames, so that two pieces that meet are as loud as one."""
    for n in range(max(0, first), min(len(sound) // 2, first + frames)):
        share = (n - first + 0.5) / frames
        share = share if rising else 1 - share
        sound[2 * n] *= share
        sound[2 * n + 1] *= share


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
