"""One call: the timeline of a clip in, the file out."""

from __future__ import annotations

import asyncio
import os
import re
import tempfile
import time
from collections.abc import Awaitable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ...settings import get_settings
from ..ffmpeg import (
    DELIVERY_AAC_ARGS,
    DELIVERY_X264_ARGS,
    FFmpegError,
    _run,
    probe_media,
    time_limit,
    together,
)
from .pictures import BT709, Source, draw_picture, last_source_second, read_source
from .sound import lay_music, lay_sounds, loudness, master
from .texts import text_layer
from .timeline import Fault, Music, Timeline, TimelineRefused, read_timeline
from .voice import RATE, decode, voice_track

# Pictures drawn at the same time. More does not go faster: a 4K decoder already uses four cores.
_AT_ONCE = 5
# A time a little past the last frame is a rounding, not a mistake.
_END_TOLERANCE_S = 0.08


@dataclass(frozen=True)
class Rendered:
    path: str
    seconds: float
    loudness_lufs: float
    took: dict[str, float] = field(default_factory=dict)


async def render_timeline(
    timeline: Mapping[str, Any] | Timeline, *, source: str, out_path: str,
    voice_source: str | None = None, workdir: str | None = None,
) -> Rendered:
    """Renders a clip exactly as described, or says why it cannot.

    ``voice_source`` is the file to take the voice from when the sound of the source lives
    apart. Raises ``TimelineRefused`` when the description is wrong, before anything is
    decoded, and ``FFmpegError`` when a step fails. Nothing is left at ``out_path`` then.
    """
    started, took = time.monotonic(), {}
    line = timeline if isinstance(timeline, Timeline) else read_timeline(timeline)
    settings = get_settings()
    bins = {"ffmpeg_bin": settings.ffmpeg_bin}
    if line.music and not os.path.isfile(line.music.file):
        raise TimelineRefused([Fault("music_not_found", "music.file")])
    seen, voice, *music = await together(
        read_source(source, ffprobe_bin=settings.ffprobe_bin),
        *(_sound_seconds(file, ffprobe_bin=settings.ffprobe_bin)
          for file in (voice_source or source, line.music and line.music.file) if file))
    _check_source(line, seen, voice, *music)

    async def timed(name: str, job: Awaitable[Any]) -> Any:
        begun = time.monotonic()
        result = await job
        took[name] = round(time.monotonic() - begun, 2)
        return result

    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="clip-tracks-", dir=workdir) as folder:
        pieces, (mix, loudness), texts = await together(
            timed("pictures", _pictures(line, seen, folder, **bins)),
            timed("sound", _sound(line, voice_source or source, music, folder, **bins)),
            timed("texts", asyncio.to_thread(text_layer, line, folder)),
        )
        part = f"{out_path}.part.mp4"
        try:
            await timed("delivery", _deliver(line, pieces, texts, mix, part, folder, **bins))
            os.replace(part, out_path)
        finally:
            Path(part).unlink(missing_ok=True)
    took["total"] = round(time.monotonic() - started, 2)
    return Rendered(out_path, line.seconds, loudness, took)


async def _sound_seconds(path: str, *, ffprobe_bin: str) -> float:
    """How long the sound of a file lasts: 0 when it has none."""
    media = await probe_media(path, ffprobe_bin=ffprobe_bin)
    return (media.audio_duration_seconds or media.duration_seconds) if media.has_audio else 0.0


def _check_source(
    line: Timeline, source: Source, voice_seconds: float, music_seconds: float = 0.0,
) -> None:
    faults = [
        Fault("after_the_end_of_the_source", f"pictures[{n}]",
              f"needs {needed:.2f} s of {source.seconds:.2f}")
        for n, picture in enumerate(line.pictures) for view in picture.views
        if (needed := last_source_second(picture, view, line.fps))
        > source.seconds + _END_TOLERANCE_S
    ]
    if not voice_seconds:
        faults.append(Fault("no_sound_in_the_source", "voice"))
    faults += [
        Fault("after_the_end_of_the_source", f"voice[{n}]",
              f"needs {piece.to_ms / 1000:.2f} s of {voice_seconds:.2f}")
        for n, piece in enumerate(line.voice)
        if voice_seconds and piece.to_ms / 1000 > voice_seconds + _END_TOLERANCE_S
    ]
    if line.music and line.music.from_ms / 1000 >= music_seconds:
        faults.append(Fault("after_the_end_of_the_music", "music.from",
                            f"the file lasts {music_seconds:.2f} s"))
    if faults:
        raise TimelineRefused(faults)


def light_of(line: Timeline) -> list[float]:
    """How much of the light of the pictures is left on each frame: 0 is black."""
    light = [1.0] * line.frames
    for card in line.cards:
        for n in range(card.first, card.last):
            # Over a face the light goes down in two frames, and comes back at once.
            level = 0.0 if card.on == "black" else 0.6 if n == card.first else 0.27
            light[n] = min(light[n], level)
    for black in line.blacks:
        light[black.first:black.last] = [0.0] * (black.last - black.first)
    return light


async def _pictures(line: Timeline, source: Source, folder: str, **bins: str) -> list[
    tuple[str, int]
]:
    turn, light = asyncio.Semaphore(_AT_ONCE), light_of(line)

    async def one(n: int) -> tuple[str, int]:
        picture = line.pictures[n]
        out = os.path.join(folder, f"picture-{n:03d}.mp4")
        after = line.pictures[n + 1] if n + 1 < len(line.pictures) else None
        async with turn:
            await draw_picture(
                source, picture, fps=line.fps, out=out, workdir=folder,
                light=light[picture.first:picture.last],
                leaves=after is not None and after.enter == "flash",
                name=f"picture {n}", **bins)
        return out, picture.frames

    return await together(*map(one, range(len(line.pictures))))


async def _sound(
    line: Timeline, source: str, music_seconds: Sequence[float], folder: str, **bins: str,
) -> tuple[str, float]:
    frames = round(line.frames * RATE / line.fps)
    track, room_db = await voice_track(
        line.voice, source=source, frames=frames, workdir=folder, **bins)
    said = 0.0
    if line.sounds:
        alone = os.path.join(folder, "voice.f32")
        Path(alone).write_bytes(track.tobytes())
        said, _ = await loudness(alone, raw=True, seconds=line.seconds, **bins)
    if music := line.music:
        start = music.from_ms / 1000
        bed = await decode(
            music.file, start_s=start, seconds=min(music_seconds[0] - start, line.seconds),
            workdir=folder, **bins)
        await asyncio.to_thread(
            lay_music, track, bed, room_db=room_db, gain_db=music.gain_db,
            duck_db=music.duck_db, silences=_music_silences(line, music))
    await lay_sounds(track, line.sounds, voice_lufs=said, workdir=folder, **bins)
    return await master(track, workdir=folder, **bins)


def _music_silences(line: Timeline, music: Music) -> list[tuple[int, int]]:
    """Where the music is off, in frames of sound: when it is asked, in the dark, after the cut."""
    ms, frame = RATE / 1000, RATE / line.fps
    found = [(round(a * ms), round(b * ms)) for a, b in music.silences]
    found += [(round(black.first * frame), round(black.last * frame)) for black in line.blacks]
    if music.cut_ms is not None:
        found.append((round(music.cut_ms * ms), round(line.frames * frame)))
    return found


def _list(path: str, files: Sequence[tuple[str, int]], fps: int, option: str = "") -> str:
    """A playlist for FFmpeg. Each file starts on its own frame, whatever the ones before."""
    rows, shown = ["ffconcat version 1.0"], 0
    for file, frames in files:
        start, shown = shown, shown + frames
        length = round(shown * 1_000_000 / fps) - round(start * 1_000_000 / fps)
        rows += [f"file '{os.path.basename(file)}'", *([option] if option else []),
                 f"duration {length / 1_000_000:.6f}"]
    Path(path).write_text("\n".join(rows) + "\n")
    return path


async def _deliver(
    line: Timeline, pieces: Sequence[tuple[str, int]], texts: Sequence[tuple[str, int]],
    mix: str, out: str, folder: str, *, ffmpeg_bin: str,
) -> None:
    pictures = _list(os.path.join(folder, "pictures.txt"), pieces, line.fps)
    # Without its rate, a still counts time in twenty-fifths of a second.
    letters = _list(os.path.join(folder, "texts.txt"), texts, line.fps,
                    f"option framerate {line.fps}")
    graph = (
        "[1:v:0]scale=out_color_matrix=bt709:out_range=tv:flags=bicubic+accurate_rnd"
        "+full_chroma_int,format=yuva420p[texts];"
        "[0:v:0][texts]overlay=0:0:format=yuv420:eof_action=repeat,format=yuv420p[out]"
    )
    code, printed, errors = await _run([
        ffmpeg_bin, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
        "-f", "concat", "-safe", "0", "-i", pictures, "-f", "concat", "-safe", "0", "-i", letters,
        "-i", mix, "-filter_complex", graph, "-map", "[out]", "-map", "2:a:0",
        *DELIVERY_X264_ARGS, *BT709, "-r", str(line.fps), "-frames:v", str(line.frames),
        *DELIVERY_AAC_ARGS, "-ar", str(RATE), "-ac", "2", "-movflags", "+faststart",
        "-progress", "pipe:1", "-nostats", out,
    ], what="clip delivery", timeout_seconds=time_limit(line.seconds, base=120.0, per_second=20.0))
    if code != 0:
        raise FFmpegError(f"clip delivery failed (rc={code}): {errors.strip()[-400:]}")
    drawn = re.findall(r"^frame=\s*(\d+)", printed, re.M)
    if not drawn or int(drawn[-1]) != line.frames:
        raise FFmpegError(f"the clip has {drawn[-1] if drawn else 0} frames instead of "
                          f"{line.frames}: {errors.strip()[-300:]}")
