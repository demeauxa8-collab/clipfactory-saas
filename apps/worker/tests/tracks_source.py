"""A neutral source that says by itself which of its frames is on screen, and which of its
instants is heard: eight black or white blocks count the frames, a beep marks each half second.
"""

import asyncio
import subprocess
from array import array
from functools import lru_cache
from pathlib import Path

from app.pipeline.tracks.pictures import PUNCH_FRAMES, Source, _ends_at, frame_box
from app.pipeline.tracks.timeline import HEIGHT, WIDTH, read_timeline

FPS = 25
RATE = 48_000
SECONDS = 10
SIZE = (640, 360)
# The blocks fit in the vertical frame taken from the middle of the source.
BLOCK, FIRST_X, MIDDLE_Y, BITS = 24, 224, 180, 8
BEEP_EVERY_S, BEEP_S = 0.5, 0.06

Raw = dict


async def ffmpeg(*args: str) -> bytes:
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y", *args,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    out, err = await asyncio.wait_for(proc.communicate(), 60)
    assert proc.returncode == 0, err.decode("utf-8", "replace")
    return out


def make_source(path: Path, *, size=SIZE, seconds=SECONDS, background="110", thick=40) -> str:
    """Written once per run of the tests, in about a second. Blocks 12 pixels ``thick`` are not
    taken for a cut when many change at once."""
    wide, tall = size
    x0, y0 = wide // 2 - BITS * BLOCK // 2, (tall - thick) // 2
    counter = (
        f"if(between(X,{x0},{x0 + BITS * BLOCK - 1})*between(Y,{y0},{y0 + thick - 1}),"
        f"if(mod(floor(N/pow(2,floor((X-{x0})/{BLOCK}))),2),235,16),{background})")
    beep = (f"if(lt(mod(t,{BEEP_EVERY_S}),{BEEP_S}),0.3*sin(2*PI*1000*t),0)"
            "+0.006*(random(0)-0.5)")
    subprocess.run([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
        "-f", "lavfi", "-i", f"color=c=gray:s={wide}x{tall}:r={FPS}:d={seconds},format=yuv420p,"
        f"geq=lum='{counter}':cb=128:cr=128",
        "-f", "lavfi", "-i", f"aevalsrc='{beep}':s={RATE}:d={seconds}",
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "8", "-g", "50",
        "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
        "-c:a", "aac", "-b:a", "192k", str(path),
    ], check=True, timeout=60)
    return str(path)


def picture(at: int, until: int, start: int, **more) -> Raw:
    return {"at": at, "until": until, "from": start, "crop": [0.5, 0.5, 1], **more}


def clip(duration: int, *pictures: Raw, **more) -> Raw:
    """A timeline whose voice runs straight through, unless it says otherwise."""
    return {
        "fps": FPS, "duration": duration, "pictures": list(pictures),
        "voice": [{"at": 0, "from": 1000, "to": 1000 + duration}], **more,
    }


async def frames_of(path: str) -> list[bytes]:
    raw = await ffmpeg("-i", path, "-fps_mode", "passthrough", "-f", "rawvideo",
                       "-pix_fmt", "gray", "-")
    size = WIDTH * HEIGHT
    assert len(raw) % size == 0
    return [raw[n:n + size] for n in range(0, len(raw), size)]


async def sound_of(path: str) -> array:
    samples = array("f")
    samples.frombytes(await ffmpeg("-i", path, "-ac", "1", "-ar", str(RATE), "-f", "f32le", "-"))
    return samples


@lru_cache(maxsize=1)
def _seen() -> Source:
    return Source("", *SIZE, SECONDS, "bt709")


def number_on(frame: bytes, *, view, tall: int = HEIGHT, top: int = 0, closer: float = 1.0,
              source: Source | None = None) -> tuple[int, int]:
    """The number written on a frame, and the bits of it that are on screen."""
    source = source or _seen()
    x, y, wide, high = frame_box(source, view, tall, closer)
    x0 = source.width // 2 - BITS * BLOCK // 2
    value = mask = 0
    for bit in range(BITS):
        column = round((x0 + BLOCK * (bit + 0.5) - x) * WIDTH / wide)
        if view.mirror:
            column = WIDTH - 1 - column
        row = top + round((source.height / 2 - y) * tall / high)
        if 12 <= column < WIDTH - 12 and 12 <= row < HEIGHT - 12:
            block = [frame[(row + dy) * WIDTH + column + dx] for dy in (-8, 0, 8)
                     for dx in (-8, 0, 8)]
            mask |= 1 << bit
            value |= (sum(block) / len(block) > 128) << bit
    return value, mask


def shown(raw: Raw, frames: list[bytes], n: int) -> None:
    """Checks every frame of a picture against the frame of the source the timeline asks."""
    line = read_timeline(raw)
    item = line.pictures[n]
    talls = [HEIGHT] if len(item.views) == 1 else [round(HEIGHT * item.views[0].share)]
    talls += [HEIGHT - talls[0]] if len(item.views) == 2 else []
    for frame in range(item.first, item.last):
        k = frame - item.first
        if item.enter == "flash" and k < 3:
            continue
        for view, tall, top in zip(item.views, talls, (0, talls[0]), strict=False):
            closer = 1 + (_ends_at(_seen(), view, tall) - 1) * k / item.frames
            if k < PUNCH_FRAMES:
                closer *= 1 + item.punch * (1 - k / PUNCH_FRAMES) ** 3
            seen, mask = number_on(frames[frame], view=view, tall=tall, top=top, closer=closer)
            seconds = view.from_ms / 1000 + (0 if view.freeze else k / line.fps * view.speed)
            wanted = int(seconds * FPS + 0.03) & mask
            assert mask and seen == wanted, (
                f"frame {frame} of picture {n} shows {seen}, not {wanted}")
