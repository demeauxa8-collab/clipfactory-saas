"""The picture track: each picture is cut, framed, moved and lit by its own small command.

One command per picture, a few at a time, and none that opens the source for two of them:
a long graph that reads one opening from both ends is what froze FFmpeg 8.0, and fourteen
decoders of a 4K file in one process is what filled the memory. A piece comes out lossless;
only the last pass compresses.

A command can also give back small copies of what it read: the frames are decoded already, and
cameras.py finds in them what does not belong to the picture. And it always leaves some of what it
has drawn next to the piece, for whoever writes over it: ``ground`` reads them.
"""

from __future__ import annotations

import json
import math
import os
import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

from ..edl_render import COMPARED_SIDE
from ..ffmpeg import FFmpegError, _run, time_limit
from ..treatment_graph import append_tape_look
from . import colour
from .timeline import HEIGHT, WIDTH, Picture, View

# A punch snaps on the cut, then falls back over this many frames.
PUNCH_FRAMES = 6
# What is decoded before a picture, for its first frame to be the one on screen at that time.
_LEAD_S = 0.25
# And what is read after it: enough for the last frame, and for a look at what follows.
_TAIL_S = 0.5
# How far around a picture its neighbours are looked for.
_AROUND_S = 0.48
# A frame that lands a hair after its time is still the frame of that time.
_TOLERANCE_S = 0.001

# Behind a picture that does not fill the screen, its own middle: worked out this many times
# smaller, blurred until a line of writing leaves no trace (64 pixels of the screen), and as
# light as white words over a white page allow.
_SMALLER, _BLUR, _LIGHT = 16, 4, 0.45

# Half the work of a lossless H.264, to write and to read, for the same pixels.
LOSSLESS = ("-c:v", "utvideo", "-pred", "left", "-pix_fmt", "yuv420p")
PIECE = ".nut"
# What lies under the texts: a grey copy of one frame in so many, four times smaller than the
# screen. A stroke of a printed letter is still three points wide.
GROUND, GROUND_EVERY, _GROUND = (WIDTH // 4, HEIGHT // 4), 5, ".grey"
BT709 = ("-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
         "-color_range", "tv")


@dataclass(frozen=True)
class Source:
    path: str
    width: int
    height: int
    seconds: float            # of its pictures
    matrix: str               # how its colours are written: bt709, smpte170m, bt2020nc


# The shape of nearly every source, for whoever has none at hand.
WIDE = Source("", 1920, 1080, 0.0, "bt709")
# A face that nobody saw for longer than this is not there any more.
_UNSEEN_MS = 400


async def read_source(path: str, *, ffprobe_bin: str) -> Source:
    """What the pictures need to know about the file: its size as it is seen, not as stored."""
    _, out, errors = await _run([
        ffprobe_bin, "-v", "error", "-select_streams", "v:0", "-show_entries",
        "stream=width,height,color_space,duration,sample_aspect_ratio:format=duration"
        ":stream_side_data=rotation", "-of", "json", path,
    ], what="source probe", timeout_seconds=60.0)
    try:
        data = json.loads(out)
        stream = data["streams"][0]
        wide, tall = int(stream["width"]), int(stream["height"])
        seconds = float(stream.get("duration") or data["format"]["duration"])
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise FFmpegError(f"no picture can be read from the source: {errors.strip()}") from exc
    turned = [item["rotation"] for item in stream.get("side_data_list", []) if "rotation" in item]
    if turned and round(abs(float(turned[0]))) % 180 == 90:
        wide, tall = tall, wide
    matrix = str(stream.get("color_space") or "unknown")
    if matrix in ("unknown", "reserved", "gbr"):
        # Players read an unlabelled file this way.
        matrix = "bt709" if min(wide, tall) >= 720 else "smpte170m"
    return Source(path, wide, tall, seconds, matrix)


# --- framing --------------------------------------------------------------------


def frame_box(source: Source, view: View, tall: int, closer: float = 1.0) -> tuple[
    float, float, float, float
]:
    """The part of the source a view shows, kept inside the picture: x, y, width, height. A frame
    taller than the picture has all of its height inside."""
    zoom = view.zoom * closer
    height = source.height / zoom
    width = height * WIDTH / tall
    if width > source.width / max(1.0, closer):
        width = source.width / max(1.0, closer)
        height = width * tall / WIDTH
    x = min(max(view.cx * source.width - width / 2, 0.0), source.width - width)
    highest, lowest = sorted((0.0, source.height - height))
    y = min(max(view.cy * source.height - height / 2, highest), lowest)
    return x, y, width, height


def _ends_at(source: Source, view: View, tall: int) -> float:
    """How much closer a view ends. It may only pull back as far as the source goes: to its full
    height, or to its full width when the frame is already taller."""
    _, _, width, height = frame_box(source, view, tall)
    tallest = height / source.height
    return max(view.zoom_to, width / source.width, tallest if tallest <= 1 else 0.0)


def _closer(end: float, punch: float, frame: float, frames: int) -> float:
    """How much closer than its first framing a view is on one frame of its picture."""
    value = 1 + (end - 1) * frame / max(1, frames)
    if punch and frame < PUNCH_FRAMES:
        value *= 1 + punch * (1 - frame / PUNCH_FRAMES) ** 3
    return value


def faces_on(
    source: Source, picture: Picture, frame: int, fps: int,
) -> list[tuple[float, float, float]]:
    """Where the faces are on a frame of the clip, in pixels of the screen: their eyebrows, their
    mouth and their chin."""
    found, top, n = [], 0, frame - picture.first
    for view, tall in zip(picture.views, _heights(picture), strict=True):
        after = 0.0 if view.freeze else 1000 * n / fps * view.speed
        at, *face = min(view.faces, key=lambda seen: abs(seen[0] - after), default=(math.inf,))
        if abs(at - after) <= _UNSEEN_MS:
            closer = _closer(_ends_at(source, view, tall), picture.punch, n, picture.frames)
            _, y, _, high = frame_box(source, view, tall, closer)
            brows, mouth, chin = (min(tall, max(0.0, (height * source.height - y) / high * tall))
                                  for height in face)
            if brows < chin:
                found.append((top + brows, top + mouth, top + chin))
        top += tall
    return found


def _number(value: float) -> str:
    return f"{value:.6f}".rstrip("0").rstrip(".")


def framing(
    source: Source, view: View, *, tall: int, frames: int, punch: float, skip: int, name: str,
) -> str:
    """The filters that take the view out of the source, at the size of the screen."""
    end = _ends_at(source, view, tall)
    if not punch and abs(end - 1) < 1e-4:
        return _drawn(source, _even_box(source, frame_box(source, view, tall)), WIDTH, tall, name)
    # The framing moves by fractions of a pixel. Work on the widest box of the move, at the
    # scale of the closest one, and read every point of the screen where it falls.
    steps = [_closer(end, punch, n, frames) for n in range(frames)]
    x, y, w, h = _even_box(source, frame_box(source, view, tall, min(steps)))
    closest = frame_box(source, view, tall, max(steps))
    scale = min(tall / closest[3], 1.6 * tall / h)
    work_w, work_h = max(WIDTH, _even(w * scale)), max(tall, _even(h * scale))
    sx, sy = work_w / w, work_h / h
    # The same box as frame_box, written for FFmpeg; `on` counts frames from 1.
    n = f"(on-1+{skip})"
    closer = f"(1+{_number(end - 1)}*{n}/{max(1, frames)})"
    if punch:
        closer += (f"*(1+{_number(punch)}*if(lt({n},{PUNCH_FRAMES}),"
                   f"pow(1-{n}/{PUNCH_FRAMES},3),0))")
    _, _, plain_w, plain_h = frame_box(source, view, tall)
    bw, bh = f"({_number(plain_w)}/({closer}))", f"({_number(plain_h)}/({closer}))"
    left = f"clip({_number(view.cx * source.width)}-{bw}/2,0,{source.width}-{bw})"
    below = f"{source.height}-{bh}"
    top = f"clip({_number(view.cy * source.height)}-{bh}/2,min(0,{below}),max(0,{below}))"
    x0, y0 = f"(({left})-{x})*{_number(sx)}", f"(({top})-{y})*{_number(sy)}"
    # The screen is the top left corner of the working picture: the corners asked are those
    # the whole working picture would have, further than the box in the same proportion.
    wide, high = _number(work_w / WIDTH * sx), _number(work_h / tall * sy)
    x1, y1 = f"({x0}+{bw}*{wide})", f"({y0}+{bh}*{high})"
    corners = f"x0='{x0}':y0='{y0}':x1='{x1}':y1='{y0}':x2='{x0}':y2='{y1}':x3='{x1}':y3='{y1}'"
    return (
        f"{_drawn(source, (x, y, w, h), work_w, work_h, name)},"
        f"perspective={corners}:sense=source:interpolation=cubic:eval=frame,"
        f"crop={WIDTH}:{tall}:0:0:exact=1"
    )


def _drawn(
    source: Source, box: tuple[int, int, int, int], wide: int, high: int, name: str,
) -> str:
    """The filters that draw a box of the source at a size. When the box is taller than the
    source, the picture lies over its own middle, larger, soft and dark."""
    x, y, w, h = box
    if h <= source.height:
        return f"crop={w}:{h}:{x}:{y}:exact=1,scale={wide}:{high}:flags=lanczos,setsar=1"
    tall, scale = source.height // 2 * 2, high / h
    narrow = _even(tall * w / h)
    grey = "(minval+maxval)/2"
    tint = f"(val-{grey})*{_LIGHT}+{grey}"
    # Ten bits all along: in eight, a ground this soft and this dark shows its steps.
    return (
        f"split=2[behind{name}][before{name}];"
        f"[behind{name}]crop={narrow}:{tall}:{x + (w - narrow) // 4 * 2}:0:exact=1,"
        f"scale={_even(WIDTH / _SMALLER)}:-2:flags=area:out_range=tv,"
        f"format=yuv444p10le,gblur=sigma={_BLUR},"
        f"lutyuv=y='(val-minval)*{_LIGHT}+minval':u='{tint}':v='{tint}',"
        f"scale={wide}:{high}:flags=bicubic,format=yuv420p10le,setsar=1[ground{name}];"
        f"[before{name}]crop={w}:{tall}:{x}:0:exact=1,"
        f"scale={wide}:{_even(tall * scale)}:flags=lanczos:out_range=tv,"
        f"format=yuv420p10le,setsar=1[picture{name}];"
        f"[ground{name}][picture{name}]overlay=0:{2 * round(-y * scale / 2)}:format=yuv420p10"
    )


def _even(value: float) -> int:
    return 2 * math.ceil(value / 2 - 1e-6)


def _even_box(source: Source, box: tuple[float, float, float, float]) -> tuple[int, int, int, int]:
    """A box on even pixels, inside the source unless it is taller."""
    x, y = 2 * math.floor(box[0] / 2 + 1e-6), 2 * math.floor(box[1] / 2 + 1e-6)
    right, bottom = _even(box[0] + box[2]), _even(box[1] + box[3])
    if box[3] <= source.height * (1 + 1e-9):
        bottom = min(bottom, source.height // 2 * 2)
    return x, y, min(right, source.width // 2 * 2) - x, bottom - y


# --- one picture ----------------------------------------------------------------


def _heights(picture: Picture) -> list[int]:
    if len(picture.views) == 1:
        return [HEIGHT]
    first = 2 * round(HEIGHT * picture.views[0].share / 2)
    return [first, HEIGHT - first]


def last_source_second(picture: Picture, view: View, fps: int) -> float:
    """The last instant of the source a view needs."""
    run = 0.0 if view.freeze else (picture.frames - 1) / fps * view.speed
    return view.from_ms / 1000 + run


@dataclass(frozen=True)
class Piece:
    """The frames of a picture that one command draws: as many as ``light`` has levels, from
    its frame ``skip`` on."""

    picture: Picture
    out: str
    light: Sequence[float]
    skip: int = 0
    leaves: bool = False      # the next one enters with a flash: this one burns out at its end
    # For each view, the frames that show its own camera, the last one excluded. The others
    # hold the nearest of them.
    own: tuple[tuple[int, int], ...] | None = None

    @property
    def frames(self) -> int:
        return len(self.light)

    @property
    def first(self) -> int:
        return self.picture.first + self.skip


@dataclass(frozen=True)
class Seen:
    """Small grey copies of a view, one per frame of the clip, one after the other. The first
    ``before`` of them come before it, and some come after its end."""

    copies: bytes
    before: int


async def draw_picture(
    source: Source, piece: Piece, *, fps: int, workdir: str, ffmpeg_bin: str,
    look: bool = False, threads: int = 4,
) -> list[Seen]:
    """Renders a piece without loss. With ``look``, says what each view of it goes through."""
    picture, count, skip, out = piece.picture, piece.frames, piece.skip, piece.out
    whole, name = picture.frames, f"picture at frame {piece.first}"
    inputs: list[str] = []
    lines: list[str] = []
    copies: list[tuple[str, int]] = []
    heights = _heights(picture)
    for n, (view, tall) in enumerate(zip(picture.views, heights, strict=True)):
        first, last = (0, 1) if view.freeze else piece.own[n] if piece.own else (0, count)
        pace = 0.0 if view.freeze else view.speed / fps
        # Past the end of the source, its last frame.
        start = min(view.from_ms / 1000 + (skip + first) * pace, source.seconds - 0.005)
        seek = max(0.0, start - (_TAIL_S if look else _LEAD_S))
        reads = start - seek + (last - first) * pace + _TAIL_S
        inputs += ["-threads", str(threads), "-ss", f"{seek:.6f}", "-t", f"{reads:.6f}",
                   "-an", "-sn", "-dn", "-i", source.path]
        speed = "" if view.freeze or view.speed == 1 else f"/{_number(view.speed)}"
        # The last frame of the source shown at or before the time of each frame of the clip.
        times = f"setpts='((PTS*TB-{_number(start - seek)}){speed}-{_TOLERANCE_S})/TB',fps={fps}"
        read = f"[{n}:v:0]"
        if look:
            around = _AROUND_S * fps / (1 if view.freeze else view.speed)
            before = int(min(around, (start - seek) * around / _AROUND_S))
            ends = before + last - first + int(around)
            copies.append((f"{out}.{n}.gray", before))
            x, y, w, h = _even_box(source, frame_box(source, view, tall))
            lines.append(
                f"{read}split=2[read{n}][look{n}];"
                f"[look{n}]{times}:start_time={-before / fps:.6f}:round=up,"
                f"trim=end_frame={ends},crop={w}:{min(h, source.height)}:{x}:{max(0, y)}:exact=1,"
                f"scale={COMPARED_SIDE}:{COMPARED_SIDE}:flags=area,format=gray,"
                f"setpts=N/({fps}*TB)[copy{n}]")
            read = f"[read{n}]"
        held = f"tpad=start={first}:start_mode=clone:stop=-1:stop_mode=clone"
        lines.append(
            f"{read}{times}:start_time=0:round=up,"
            + (f"trim=end_frame={last - first}," if last - first < count else "")
            + (f"{held},setpts=N/({fps}*TB)," if first else "tpad=stop=-1:stop_mode=clone,")
            + f"trim=end_frame={count},"
            + framing(source, view, tall=tall, frames=whole, punch=picture.punch, skip=skip,
                      name=str(n))
            + (",hflip" if view.mirror and not view.writing else "") + f"[view{n}]"
        )
    joined = "[view0]"
    if len(picture.views) == 2:
        lines.append("[view0][view1]vstack=inputs=2[both]")
        joined = "[both]"
    every = colour.tables(
        picture.look, first=picture.first, frames=whole, fps=fps,
        enters=picture.enter == "flash", leaves=piece.leaves,
        light=[1.0] * skip + list(piece.light) + [1.0] * (whole - skip - count),
    )[skip:skip + count]
    while len(every) > 1 and every[-1] == every[-2]:
        every.pop()               # the last table stays in place by itself
    clut = os.path.join(workdir, f"{Path(out).stem}.lut")
    Path(clut).write_bytes(b"".join(every))
    inputs += ["-f", "rawvideo", "-pixel_format", "rgb48le", "-video_size",
               f"{colour.SIDE}x{colour.SIDE}", "-framerate", str(fps), "-i", clut]
    lines += [
        # Packed colours: on planar ones, haldclut takes red for green (FFmpeg 8.1).
        f"{joined}scale=in_color_matrix={source.matrix}:flags=bicubic+accurate_rnd"
        "+full_chroma_int+full_chroma_inp,format=rgb48le[plain]",
        f"[{len(picture.views)}:v:0]format=rgb48le[table]",
        "[plain][table]haldclut=interp=tetrahedral,"
        "scale=out_color_matrix=bt709:out_range=tv:flags=bicubic+accurate_rnd+full_chroma_int,"
        f"format=yuv420p,setsar=1,setpts=N/({fps}*TB),split=2[out][drawn]",
        f"[drawn]select='not(mod(n,{GROUND_EVERY}))',"
        f"scale={GROUND[0]}:{GROUND[1]}:flags=area,format=gray[ground]",
    ]
    code, printed, errors = await _run([
        ffmpeg_bin, "-hide_banner", "-loglevel", "error", "-nostdin", "-y", *inputs,
        "-filter_complex", ";".join(lines), "-progress", "pipe:1", "-nostats",
        "-map", "[out]", "-frames:v", str(count), "-r", str(fps), *LOSSLESS, *BT709, out,
        *(option for name, path in (
            ("ground", out + _GROUND), *((f"copy{n}", path) for n, (path, _) in enumerate(copies)))
          for option in ("-map", f"[{name}]", "-fps_mode", "passthrough", "-f", "rawvideo", path)),
    ], what=name, timeout_seconds=time_limit(count / fps, base=90.0, per_second=30.0))
    if code != 0:
        raise FFmpegError(f"{name} failed (rc={code}): {errors.strip()[-400:]}")
    os.unlink(clut)
    _all_there(printed, count, name, errors)
    seen = [Seen(Path(path).read_bytes(), before) for path, before in copies]
    for path, _ in copies:
        os.unlink(path)
    return seen


def ground(pieces: Sequence[tuple[str, int]], frame: int) -> Image.Image | None:
    """What the pieces of the picture track, each with its number of frames, show on a frame of the
    clip: the last copy before it. None while a tape runs back."""
    for out, frames in pieces:
        if frame < frames:
            copies, (wide, high) = Path(out + _GROUND), GROUND
            if not copies.exists():
                return None
            with copies.open("rb") as file:
                file.seek(frame // GROUND_EVERY * wide * high)
                return Image.frombytes("L", GROUND, file.read(wide * high))
        frame -= frames
    return None


# --- a tape that runs back ------------------------------------------------------


async def run_back(
    before: str, seen: Sequence[int], *, frames: int, fps: int, out: str, name: str,
    ffmpeg_bin: str,
) -> None:
    """The frames already shown, backwards, on a tape that starts fast and stops on the first.

    ``before`` lists the finished pieces; ``seen`` the frames of the clip the tape goes over.
    """
    last = len(seen) - 1
    # The first image of the tape is not the one on screen, or nothing would seem to happen.
    wanted = [seen[round(last * (1 - (n + 1) / frames) ** 1.5)] for n in range(frames)]
    kept = sorted(set(wanted))
    # A tape longer than what it goes over shows some frames twice.
    order = "+".join(f"eq(n,{frame})" for frame in kept)
    places = [len(kept) - 1 - kept.index(frame) for frame in wanted]
    times = "+".join(f"eq(N,{n})*{places.index(n)}" for n in range(len(kept)))
    lines: list[str] = []
    append_tape_look(
        lines, source="0:v:0", target="tape", frames=frames, fps=fps, width=WIDTH, height=HEIGHT,
        first=f"select='{order}',setpts=N/({fps}*TB),reverse,setpts='({times})/({fps}*TB)',"
              f"fps={fps}:start_time=0,tpad=stop=-1:stop_mode=clone,trim=end_frame={frames},"
              f"setpts=N/({fps}*TB),")
    code, printed, errors = await _run([
        ffmpeg_bin, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
        "-f", "concat", "-safe", "0", "-i", before, "-filter_complex", ";".join(lines),
        "-map", "[tape]", "-frames:v", str(frames), "-r", str(fps), *LOSSLESS, *BT709,
        "-progress", "pipe:1", "-nostats", out,
    ], what=name, timeout_seconds=time_limit(seen[-1] / fps, base=90.0, per_second=10.0))
    if code != 0:
        raise FFmpegError(f"{name} failed (rc={code}): {errors.strip()[-400:]}")
    _all_there(printed, frames, name, errors)


def _all_there(printed: str, frames: int, name: str, errors: str) -> None:
    drawn = re.findall(r"^frame=\s*(\d+)", printed, re.M)
    if not drawn or int(drawn[-1]) != frames:
        raise FFmpegError(f"{name} has {drawn[-1] if drawn else 0} frames instead of {frames}: "
                          f"{errors.strip()[-300:]}")
