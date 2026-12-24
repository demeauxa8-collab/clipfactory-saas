"""The rushes of a clip: the parts of the source it is made of, in one small file.

The source is deleted when a job ends. With its rushes and its timeline, a clip can be made again
weeks later, with other texts, another framing or fewer effects, and nothing else of it changes.

Nothing is encoded: the packets of the source are copied as they are, so a frame of the rushes is
the frame of the source, bit for bit, and it weighs no more. Times move by whole seconds only: that
is a whole number of ticks in every time base and of milliseconds in the timeline, so nothing is
rounded, and FFmpeg finds each frame and each sample exactly where it was. A sound that was never
compressed is the one exception: it is encoded once.
"""

from __future__ import annotations

import copy
import math
import os
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any

from ...settings import get_settings
from ..ffmpeg import FFmpegError, _run, time_limit, together
from .pictures import last_source_second
from .timeline import Timeline, read_timeline
from .voice import room_place

# Kept on both sides of what is shown or said: a cut may still move.
_AIR_S = 1.0
# And read around that: the renderer looks half a second back at the camera, and an eighth on both
# sides of a voice for a quiet place to cut. In some containers FFmpeg starts 0.13 s before what it
# is asked.
_BACK_S, _AHEAD_S = 0.7, 0.15
# In a file, the sound of an instant may be written this long before or after its picture.
_APART_S = 1.5
# Between two passages, for nothing of the first to fall into the second.
_GAP_S = 2.0
# The rushes begin like the source, on its first frame: a time means the same thing in both.
_OPENING_S = 0.2
# With frames out of order, a picture is decoded this long before it is shown, at most.
_LEAD_S = 0.5
# A container takes back what it held: its codecs, and its times to the tick. Any other is an mp4.
_CONTAINERS = {".mov": (".mov", "mov"), ".mkv": (".mkv", "matroska"), ".webm": (".mkv", "matroska")}
# For a sound that was never compressed.
_ENCODED = ("-c:a", "aac", "-b:a", "256k")
_UNKNOWN = ("", "N/A")
# More ticks than any file has before its zero.
_FAR = 10**12

Span = tuple[float, float]


@dataclass(frozen=True)
class Passage:
    """A stretch of the source, in seconds, found ``shift`` seconds earlier in the rushes."""

    first: float
    last: float
    shift: int


async def pack(timeline: Mapping[str, Any], source: str, folder: str) -> tuple[str, dict[str, Any]]:
    """Writes the rushes of a clip in ``folder``. Returns the file, and the same timeline with its
    times in that file, and what it holds: the renderer refuses to look elsewhere. Raises
    ``TimelineRefused`` like the renderer, and ``FFmpegError`` when a packet the clip needs is not
    in the rushes."""
    line = read_timeline(timeline)
    bins = get_settings()
    (begins, turned), encoded = await together(
        _begins(source, bins.ffprobe_bin), uncompressed(source, bins.ffprobe_bin))
    seen, heard = ([(max(0.0, a - _BACK_S), b + _AHEAD_S) for a, b in spans]
                   for spans in (_shown(line), _said(line)))
    keys = await _keyframes([a for a, _ in seen + heard], begins, source, bins.ffprobe_bin)
    # A picture can only be decoded from the key frame before it. From another one, in the passage
    # before, some films show anything until the next key frame.
    seen = _joined((min(a, keys[a]), b) for a, b in seen)
    heard = _joined([(min(a, keys[a]), b) for a, b in heard] + seen, _APART_S + _GAP_S)
    passages = _laid_out(heard)
    suffix, container = _CONTAINERS.get(Path(source).suffix.lower(), (".mp4", "mp4"))
    out = os.path.join(folder, f"rushes{suffix}")
    # What an encoder adds before its first sample is only hidden in a file that begins at zero.
    starts = 0.0 if encoded else begins
    await _copy(source, out, seen, heard, passages, begins, starts, turned, encoded, folder,
                container, bins.ffmpeg_bin)
    (there, _), *_ = await together(
        _begins(out, bins.ffprobe_bin),
        _nothing_missing("v", seen, passages, (source, begins), (out, starts), False,
                         bins.ffprobe_bin),
        _nothing_missing("a", heard, passages, (source, begins), (out, starts), encoded,
                         bins.ffprobe_bin))
    if abs(there - starts) > 0.0005:  # every time in them would mean another one
        raise FFmpegError(f"the rushes begin at {there:.3f} s and not at {starts:.3f} s")
    first, last = room_place(line.voice)
    shift = 1000 * _shift(first / 1000, passages)
    return out, _moved(timeline, passages) | {"kept": {
        "pictures": _held(seen, passages), "voice": _held(heard, passages),
        "room": {"from": first - shift, "to": last - shift}}}


def _shown(line: Timeline) -> list[Span]:
    """Where the pictures are taken from, two that touch being one. A still or a slow motion may
    be played at its own pace one day: enough is kept for it."""
    return _joined([
        (max(0.0, view.from_ms / 1000 - _AIR_S),
         max(last_source_second(picture, view, line.fps),
             view.from_ms / 1000 + picture.frames / line.fps) + _AIR_S)
        for picture in line.pictures for view in picture.views])


def _said(line: Timeline) -> list[Span]:
    """Where the voice is taken from, and the room behind it."""
    return _joined([(max(0.0, a / 1000 - _AIR_S), b / 1000 + _AIR_S) for a, b in (
        room_place(line.voice), *((piece.from_ms, piece.to_ms) for piece in line.voice))])


def _joined(spans: Iterable[Span], reach: float = 0.0) -> list[Span]:
    out: list[Span] = []
    for first, last in sorted(spans):
        if out and first <= out[-1][1] + reach:
            first, last = out[-1][0], max(out.pop()[1], last)
        out.append((first, last))
    return out


def _laid_out(spans: Sequence[Span]) -> list[Passage]:
    """The passages one after the other, each as early as it can."""
    passages = [Passage(0.0, _OPENING_S, 0)]
    for first, last in spans:
        before = passages[-1]
        if first <= before.last + _APART_S + _GAP_S:
            passages[-1] = Passage(before.first, max(before.last, last), before.shift)
        else:
            shift = math.floor(first - (before.last - before.shift) - _GAP_S)
            passages.append(Passage(first, last, shift))
    return passages


def _shift(second: float, passages: Sequence[Passage]) -> int:
    for passage in passages:
        if passage.first - 0.001 <= second <= passage.last + 0.001:
            return passage.shift
    raise ValueError(f"{second} s of the source is not in the rushes")


def _held(spans: Sequence[Span], passages: Sequence[Passage]) -> list[dict[str, int]]:
    """What may be asked of the rushes for one track, in their own milliseconds: less than what
    they hold, since the renderer reads around what it is asked."""
    return [{"from": math.ceil(1000 * (first + _BACK_S if first else 0.0)) - shift,
             "to": math.floor(1000 * (last - _AHEAD_S)) - shift}
            for first, last in spans for shift in (1000 * _shift(first, passages),)]


def _moved(timeline: Mapping[str, Any], passages: Sequence[Passage]) -> dict[str, Any]:
    out = copy.deepcopy(dict(timeline))
    for piece in out["voice"]:
        shift = 1000 * _shift(piece["from"] / 1000, passages)
        piece["from"], piece["to"] = piece["from"] - shift, piece["to"] - shift
    for picture in out["pictures"]:
        for view in picture.get("stack") or [picture]:
            view["from"] -= 1000 * _shift(view["from"] / 1000, passages)
        if picture.get("stack"):  # the time of the picture itself is not shown
            picture["from"] = picture["stack"][0]["from"]
    return out


# --- reading and writing packets ------------------------------------------------


async def _probe(path: str, entries: str, ffprobe_bin: str, *options: str) -> list[list[str]]:
    code, out, errors = await _run([
        ffprobe_bin, "-v", "error", *options, "-show_entries", entries,
        "-of", "csv=print_section=0", path,
    ], what="packet probe", timeout_seconds=120.0)
    if code != 0:
        raise FFmpegError(f"the packets of the source cannot be read: {errors.strip()[-300:]}")
    return [row.split(",") for row in out.splitlines() if row.strip()]


async def uncompressed(path: str, ffprobe_bin: str) -> bool:
    """Whether a sound is written as it is, the way cameras do. FFmpeg never cuts it twice into
    the same packets, so nothing could tell that one of them is missing."""
    codec = await _probe(path, "stream=codec_name", ffprobe_bin, "-select_streams", "a:0")
    return bool(codec) and codec[0][0].startswith("pcm_")


async def _begins(path: str, ffprobe_bin: str) -> tuple[float, list[str]]:
    """The time of the first packet of a file, FFmpeg counts from there. And how it is turned to
    be seen, which a playlist forgets: a phone films upright and writes it lying down."""
    start, turned = await together(
        _probe(path, "format=start_time", ffprobe_bin),
        _probe(path, "stream_side_data=rotation", ffprobe_bin, "-select_streams", "v:0"))
    turned = [value for row in turned for value in row if value not in _UNKNOWN]
    return (float(start[0][0]) if start and start[0][0] not in _UNKNOWN else 0.0,
            ["-display_rotation", turned[0]] if turned else [])


async def _keyframes(
    instants: Sequence[float], begins: float, source: str, ffprobe_bin: str,
) -> dict[float, float]:
    """For each instant, the time of the key frame a decoder starts from to show it."""
    rows = await _probe(
        source, "packet=pts_time,dts_time", ffprobe_bin, "-select_streams", "v:0",
        "-read_intervals", ",".join(f"{begins + instant:.6f}%+#1" for instant in instants))
    if len(rows) != len(instants):
        raise FFmpegError(f"{len(rows)} key frames found for {len(instants)} passages")
    return {
        instant: max(0.0, float(next(value for value in row if value not in _UNKNOWN)) - begins)
        for instant, row in zip(instants, rows, strict=True)
    }


async def _copy(
    source: str, out: str, seen: Sequence[Span], heard: Sequence[Span],
    passages: Sequence[Passage], begins: float, starts: float, turned: Sequence[str],
    encoded: bool, folder: str, container: str, ffmpeg_bin: str,
) -> None:
    """One pass over a playlist of the passages."""
    seen, heard = (_joined([(0.0, _OPENING_S), *spans]) for spans in (seen, heard))
    # Asked at its key frame, a passage may come without its first packets, or with their time
    # guessed: it is asked before.
    asked = [max(0.0, first - _LEAD_S) for first, _ in heard]
    places = [first - _shift(second, passages)
              for first, (second, _) in zip(asked, heard, strict=True)]
    name = os.path.abspath(source).replace("'", "'\\''")
    rows = ["ffconcat version 1.0"]
    for n, (_, last) in enumerate(heard):
        rows += [f"file '{name}'", f"outpoint {begins + last + _APART_S:.6f}"]
        if n:
            rows.append(f"inpoint {begins + asked[n]:.6f}")
        if n + 1 < len(heard):
            rows.append(f"duration {places[n + 1] - places[n]:.6f}")
    script = os.path.join(folder, "rushes.txt")
    Path(script).write_text("\n".join(rows) + "\n")

    def within(spans: Sequence[Span], clock: str = "dts*tb") -> str:
        return "+".join(
            f"between({clock},{first - shift - _LEAD_S:.6f},{last - shift:.6f})"
            for first, last in spans for shift in (_shift(first, passages),))

    def only(kept: str, clock: str) -> str:
        """What is read too early or too late is dropped. So is what falls back into the passage
        before: it is not newer than all that was read until then."""
        now = f"{clock}+{_FAR}"
        return f"({kept})*gt({now},ld(0))+0*st(0,max({now},ld(0)))"

    # A sound is decoded from the key frame before it. Started from elsewhere, its first
    # samples are not quite the same: the key frames stay where nothing else is seen.
    pictures = only(f"{within(seen)}+key*({within(heard)})", "dts")
    if encoded:
        sound = [*_ENCODED, "-af", f"aselect='{only(within(heard, 't'), 'pts')}'"]
    else:
        sound = ["-bsf:a", f"noise=drop='not({only(within(heard), 'dts')})'"]
    code, _, errors = await _run([
        ffmpeg_bin, "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-copyts", *turned,
        "-f", "concat", "-safe", "0", "-auto_convert", "0", "-i", script,
        "-map", "0:v:0", "-map", "0:a:0", "-c", "copy",
        "-bsf:v", f"noise=drop='not({pictures})'", *sound,
        "-map_metadata", "-1", "-map_chapters", "-1",
        # A source may begin late: from another start, a sound cut half way between two samples
        # would be rounded to the other one.
        *(["-output_ts_offset", f"{starts:.6f}"] if starts else []), "-f", container, out,
    ], what="rushes", timeout_seconds=time_limit(
        sum(b - a for a, b in heard), base=120.0, per_second=2.0))
    if code != 0:
        raise FFmpegError(f"the rushes were not written (rc={code}): {errors.strip()[-400:]}")


async def _nothing_missing(
    kind: str, spans: Sequence[Span], passages: Sequence[Passage], source: tuple[str, float],
    rushes: tuple[str, float], encoded: bool, ffprobe_bin: str,
) -> None:
    """The source is about to be deleted: nobody could tell later. Every packet the clip needs is
    looked for in the rushes, at its time and with its size. When they were encoded, the new ones
    must be there at that time. Each file comes with the time it begins at."""
    async def packets(
        path: str, begins: float, *options: str,
    ) -> list[tuple[Fraction, Fraction, str]]:
        rows = await _probe(
            path, "packet=pts,duration,size:stream=time_base", ffprobe_bin,
            "-select_streams", f"{kind}:0", *options)
        base = Fraction(rows.pop()[0])
        ticks = round(Fraction(f"{begins:.6f}") / base)
        return [((int(pts) - ticks) * base, 0 if lasts in _UNKNOWN else int(lasts) * base, size)
                for pts, lasts, size, *_ in rows if pts not in _UNKNOWN]

    there = await packets(*rushes)
    exact = {(time, size) for time, _, size in there}
    # A Matroska rounds the time of each packet.
    covered = _joined(((time, time + lasts) for time, lasts, _ in there), reach=0.002)

    def found(time: Fraction, size: str) -> bool:
        return any(a <= time < b for a, b in covered) if encoded else (time, size) in exact

    for first, last in spans:
        shift, zero = _shift(first, passages), source[1]
        for time, _, size in await packets(
            *source, "-read_intervals", f"{zero + first:.6f}%{zero + last:.6f}",
        ):
            # Asked at a rounded time, a file is sometimes read from the key frame before.
            if time >= first - 0.00001 and not found(time - shift, size):
                raise FFmpegError(
                    f"the {'picture' if kind == 'v' else 'sound'} at {float(time):.3f} s of the "
                    "source is not in the rushes")
