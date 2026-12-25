"""One call: the timeline of a clip in, the file out."""

from __future__ import annotations

import asyncio
import os
import re
import tempfile
import threading
import time
from collections.abc import Awaitable, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import groupby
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
    until_done,
)
from .cameras import on_their_own
from .pictures import (
    BT709,
    PIECE,
    Piece,
    Source,
    draw_picture,
    last_source_second,
    read_source,
    run_back,
)
from .sound import lay_music, lay_sounds, loudness, master
from .texts import text_layer
from .timeline import Fault, Music, Sound, Timeline, TimelineRefused, read_timeline
from .voice import RATE, decode, voice_track

# Pictures drawn at the same time. More does not go faster: a 4K decoder already uses four cores.
_AT_ONCE = 5
# Nobody speaks over a tape that runs back: it may be as loud as the voice was.
_REWIND_GAIN_DB, _TAPE_STOPS_MS = -8.0, 40
_SENT_GAIN_DB, _SAME_SOUND_MS = -13.0, 150
# A time a little past the last frame is a rounding, not a mistake. The pictures of a file often
# stop before its sound, and the last sentence of an episode is often the one that counts: past
# the end, its last picture is held over silence, for this long at most, and it is said.
_ROUNDING_S, _HELD_S = 0.08, 0.5


@dataclass(frozen=True)
class Rendered:
    path: str
    seconds: float
    loudness_lufs: float
    took: dict[str, float] = field(default_factory=dict)
    # What was asked and is not in the clip, or not where it was asked: a mirror refused by some
    # writing, frames of another camera, pictures past the end of the source.
    pictures: list[dict[str, Any]] = field(default_factory=list)


async def render_timeline(
    timeline: Mapping[str, Any] | Timeline, *, source: str, out_path: str,
    voice_source: str | None = None, workdir: str | None = None, own_cameras: bool = False,
) -> Rendered:
    """Renders a clip exactly as described, or says why it cannot.

    ``voice_source`` is the file to take the voice from when the sound of the source lives
    apart. With ``own_cameras``, the few frames of another camera that a picture catches at its
    ends are covered (cameras.py). ``pictures`` tells every such thing that was done. Raises
    ``TimelineRefused`` when the description is wrong, before anything is decoded, and
    ``FFmpegError`` when a step fails. Nothing is left at ``out_path`` then.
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
        (pieces, notes), (mix, loudness), texts = await together(
            timed("pictures", _pictures(line, seen, folder, own_cameras=own_cameras, **bins)),
            timed("sound", _sound(line, voice_source or source, music, folder, **bins)),
            timed("texts", _texts(line, folder)),
        )
        part = f"{out_path}.part.mp4"
        try:
            await timed("delivery", _deliver(line, pieces, texts, mix, part, folder, **bins))
            os.replace(part, out_path)
        finally:
            Path(part).unlink(missing_ok=True)
    took["total"] = round(time.monotonic() - started, 2)
    return Rendered(out_path, line.seconds, loudness, took, notes)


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
        > source.seconds + _HELD_S
    ]
    if not voice_seconds:
        faults.append(Fault("no_sound_in_the_source", "voice"))
    faults += [
        Fault("after_the_end_of_the_source", f"voice[{n}]",
              f"needs {piece.to_ms / 1000:.2f} s of {voice_seconds:.2f}")
        for n, piece in enumerate(line.voice)
        if voice_seconds and piece.to_ms / 1000 > voice_seconds + _HELD_S
    ]
    if line.kept:
        needs = [(f"pictures[{n}]", line.kept.pictures, view.from_ms,
                  round(1000 * last_source_second(picture, view, line.fps)))
                 for n, picture in enumerate(line.pictures) for view in picture.views]
        needs += [(f"voice[{n}]", line.kept.voice, piece.from_ms, piece.to_ms)
                  for n, piece in enumerate(line.voice)]
        faults += [
            Fault("not_in_the_rushes", where, f"needs {first} to {last} ms")
            for where, stretches, first, last in needs
            if not any(a <= first and last <= b for a, b in stretches)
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


async def _pictures(
    line: Timeline, source: Source, folder: str, *, own_cameras: bool = False, **bins: str,
) -> tuple[list[tuple[str, int]], list[dict[str, Any]]]:
    """The pieces of the picture track, in order, each with its number of frames, and what was
    not drawn as it was asked."""
    turn, light = asyncio.Semaphore(_AT_ONCE), light_of(line)
    # Whose frame is it: a picture's, unless a tape runs over it.
    owner: list[tuple[str, int]] = [
        ("picture", n) for n, picture in enumerate(line.pictures) for _ in range(picture.frames)]
    for n, rewind in enumerate(line.rewinds):
        owner[rewind.first:rewind.last] = [("rewind", n)] * (rewind.last - rewind.first)
    runs = [(whose, [*frames]) for whose, frames in groupby(range(line.frames), owner.__getitem__)]
    pieces = [(os.path.join(folder, f"{kind}-{frames[0]:05d}{PIECE}"), len(frames))
              for (kind, _), frames in runs]
    drawn = [
        Piece(line.pictures[n], out, light[frames[0]:frames[-1] + 1],
              skip=frames[0] - line.pictures[n].first,
              leaves=[p.enter for p in line.pictures[n + 1:n + 2]] == ["flash"])
        for ((kind, n), frames), (out, _) in zip(runs, pieces, strict=True) if kind == "picture"]

    async def draw(piece: Piece, look: bool) -> Any:
        async with turn:
            return await draw_picture(
                source, piece, fps=line.fps, workdir=folder, look=look, **bins)

    seen = await together(*(draw(piece, own_cameras) for piece in drawn))
    notes: list[dict[str, Any]] = []
    for picture in line.pictures:
        for side, view in enumerate(picture.views):
            note = {"at_frame": picture.first, "frames": picture.frames, "view": side}
            if view.mirror and view.writing:
                notes.append(note | {"not_mirrored": "writing"})
            past = last_source_second(picture, view, line.fps) - source.seconds
            if past > _ROUNDING_S:
                notes.append(note | {"held_at_the_end_ms": round(1000 * past)})
    if own_cameras:
        right, found = await asyncio.to_thread(on_their_own, drawn, seen, line.fps)
        notes += found
        await together(*(draw(piece, False) for piece, was in zip(right, drawn, strict=True)
                         if piece is not was))
    # A tape shows what is already there, another tape included: one after the other.
    for piece, ((kind, n), frames) in enumerate(runs):
        if kind == "rewind":
            seen_before = [f for f in range(line.rewinds[n].to, frames[0]) if light[f] == 1.0]
            await run_back(
                _list(os.path.join(folder, "before.txt"), pieces[:piece], line.fps),
                seen_before or [line.rewinds[n].to], frames=len(frames), fps=line.fps,
                out=pieces[piece][0], name=f"rewind {n}", **bins)
    return pieces, notes


async def _texts(line: Timeline, folder: str) -> list[tuple[str, int]]:
    """Drawn in a thread. Nobody can interrupt it: it is asked to stop, and waited for, or it
    would still write in the folder while it is deleted."""
    stop = threading.Event()
    drawing = asyncio.get_running_loop().run_in_executor(
        None, text_layer, line, folder, stop.is_set)
    try:
        return await asyncio.shield(drawing)
    except asyncio.CancelledError as first:
        stop.set()
        if told := await until_done(drawing):
            raise told from first
        raise


async def _sound(
    line: Timeline, source: str, music_seconds: Sequence[float], folder: str, **bins: str,
) -> tuple[str, float]:
    frames = round(line.frames * RATE / line.fps)
    track, room_db = await voice_track(
        line.voice, source=source, frames=frames, workdir=folder,
        room_at=line.kept.room if line.kept else None, **bins)
    said, sounds = 0.0, [*line.sounds, *_sounds_of_gestures(line)]
    if sounds:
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
    await lay_sounds(track, sounds, voice_lufs=said, workdir=folder, **bins)
    return await master(track, workdir=folder, **bins)


def _sounds_of_gestures(line: Timeline) -> list[Sound]:
    """The sound a gesture comes with, unless the timeline has already put one there."""
    ms = 1000 / line.fps
    found = [
        Sound(round(rewind.first * ms), "rewind", _REWIND_GAIN_DB,
              lasts_ms=round((rewind.last - rewind.first) * ms) + _TAPE_STOPS_MS)
        for rewind in line.rewinds
    ]
    found += [Sound(round(message.sent * ms), "pop", _SENT_GAIN_DB) for message in line.messages]
    return [sound for sound in found if not any(
        asked.kind == sound.kind and abs(asked.at_ms - sound.at_ms) <= _SAME_SOUND_MS
        for asked in line.sounds)]


def _music_silences(line: Timeline, music: Music) -> list[tuple[int, int]]:
    """Where the music is off, in frames of sound: when it is asked, in the dark, while the
    tape runs back, after the cut."""
    ms, frame = RATE / 1000, RATE / line.fps
    found = [(round(a * ms), round(b * ms)) for a, b in music.silences]
    found += [(round(item.first * frame), round(item.last * frame))
              for item in (*line.blacks, *line.rewinds)]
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
