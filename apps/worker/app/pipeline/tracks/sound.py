"""The sound track: the sounds under the voice, then one loudness for every clip."""

from __future__ import annotations

import math
import os
from array import array
from collections.abc import Sequence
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
from .voice import RATE, Samples, decode

# Phones and apps turn every video to about this loudness. The peaks leave room for AAC.
TARGET_LUFS, CEILING_DB = LOUDNORM_TARGET_I, LOUDNORM_TARGET_TP
_CLOSE_ENOUGH_LU = 0.3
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
    track: Samples, sounds: Sequence[Sound], *, workdir: str, ffmpeg_bin: str,
) -> None:
    pack, read = shipped_sfx_pack(), {}
    for sound in sounds:
        if sound.kind not in read:
            asset = pack.resolve(sound.kind)
            read[sound.kind] = await decode(
                str(asset.path), start_s=0.0, seconds=asset.asset.duration_seconds,
                workdir=workdir, ffmpeg_bin=ffmpeg_bin)
        add(track, read[sound.kind], round(sound.at_ms * RATE / 1000), sound.gain_db)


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
