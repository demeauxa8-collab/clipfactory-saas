"""Make the tiles people choose a look from, with the renderer their clips go through.

Run python scripts/make_look_tiles.py from the worker, on the machine that renders: the letters are
its own. Every tile has the same picture and the same words at the same instant: only the writing
changes. Make them again when looks.py changes, or pass --output-dir for a trial.
"""

from __future__ import annotations

import argparse
import asyncio
import subprocess
import tempfile
from math import sin, tau
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

from app.pipeline.tracks import read_timeline, render_timeline
from app.pipeline.tracks.looks import LOOKS
from app.pipeline.tracks.texts import written
from app.pipeline.tracks.timeline import HEIGHT, WIDTH
from app.pipeline.v4.timeline import BIG_SIZE, CAPTION_SIZE, CAPTION_Y

MEDIA = Path(__file__).resolve().parents[2] / "web" / "public" / "media"
PHOTO = MEDIA / "podcast" / "studio-host.jpg"
SHOWN = (500, 684, 1400)  # left, top and width: a mouth, never a face anybody could recognise
# Brands, erased: the middle of each, half its length, half its height, and how it leans.
MARKS = ((664, 1020, 30, 30, 0), (1612, 776, 40, 24, -62))

TILE = (480, 272)
AROUND = (780, 442)  # what a tile shows of the clip
ABOVE = 0.62  # how much of it is over the middle of the words: as in a clip, they are under a chin
HEAVIEST = 100_000, 21_000  # bytes of a tile, and of its first picture: a form opens on all three

FPS = 25
# An invented sentence, that the hand says too. It is said again and again, and a tile starts and
# ends on its last words, once they have landed: nothing jumps when it starts again.
SAID = [(0, ["Attends,"]), (720, ["on", "passe"]), (1280, ["en", "live ?"])]
TURN_MS = 3400
STARTS_MS = 1880


def pictures(top: int) -> bytes:
    """One turn of the source: the photograph where the tiles are cut, as if it was held in a hand,
    and back where it was."""
    photo = Image.open(PHOTO).convert("RGB")
    for x, y, long, tall, lean in MARKS:
        side = long + 12
        box = (x - side, y - side, x + side, y + side)
        spot = Image.new("L", (2 * side, 2 * side))
        ImageDraw.Draw(spot).ellipse(
            (side - long, side - tall, side + long, side + tall), fill=255)
        spot = spot.rotate(lean).filter(ImageFilter.GaussianBlur(3))
        # They are light, on black things: the darkest point around takes their place.
        photo.paste(photo.crop(box).filter(ImageFilter.MinFilter(11)), box, spot)
    scale = SHOWN[2] / AROUND[0]
    photo = photo.resize((round(photo.width / scale), round(photo.height / scale)),
                         Image.Resampling.LANCZOS)
    left, high = SHOWN[0] / scale - (WIDTH - AROUND[0]) / 2, SHOWN[1] / scale - top
    frames = TURN_MS * FPS // 1000
    turn = [tau * n / frames for n in range(frames)]
    return b"".join(
        photo.transform((WIDTH, HEIGHT), Image.Transform.AFFINE,
                        (1, 0, left + 7 * sin(t), 0, 1, high + 4 * sin(2 * t + 1)),
                        Image.Resampling.BICUBIC).tobytes()
        for t in turn)


def timeline(look: str) -> dict:
    """As the editor writes one: the raw look takes its sizes and its places from there."""
    captions = []
    for turn in (0, TURN_MS):
        ends = [at for at, _ in SAID[1:]] + [TURN_MS]
        for (at, words), until in zip(SAID, ends, strict=True):
            hits = until == TURN_MS
            captions.append({
                "at": turn + at, "until": turn + until, "y": CAPTION_Y,
                "size": BIG_SIZE if hits else CAPTION_SIZE, "style": "big" if hits else "word",
                "text": " ".join(words).rstrip(","),
                "words": [{"at": turn + at + 160 * n, "text": word}
                          for n, word in enumerate(words)],
            })
    long = 2 * TURN_MS
    return {
        "fps": FPS, "duration": long, "look": look, "captions": captions,
        "voice": [{"at": 0, "from": 0, "to": long}],
        "pictures": [{"at": 0, "until": long, "from": 0, "crop": [0.5, 0.5, 1]}],
    }


def ffmpeg(*args: object, given: bytes | None = None) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, args)], input=given, check=True)


async def make_tile(look: str, output_dir: Path, folder: Path) -> None:
    line = timeline(look)
    words = written(read_timeline(line))[0]
    top = 2 * round((words.y - ABOVE * AROUND[1]) / 2)  # video is cut on even pixels
    source, clip, first = folder / "source.mp4", folder / "clip.mp4", folder / "first.png"
    ffmpeg("-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{WIDTH}x{HEIGHT}", "-r", FPS, "-i", "-",
           "-f", "lavfi", "-i", "anoisesrc=color=pink:amplitude=0.05", "-shortest",
           "-vf", "scale=out_color_matrix=bt709", "-c:v", "libx264", "-crf", 8,
           "-pix_fmt", "yuv420p", "-colorspace", "bt709", "-color_primaries", "bt709",
           "-color_trc", "bt709", source, given=3 * pictures(top))
    await render_timeline(line, source=str(source), out_path=str(clip))
    starts = STARTS_MS * FPS // 1000
    cut = (f"trim=start_frame={starts}:end_frame={starts + TURN_MS * FPS // 1000},"
           f"setpts=PTS-STARTPTS,crop={AROUND[0]}:{AROUND[1]}:{(WIDTH - AROUND[0]) // 2}:{top},"
           f"scale={TILE[0]}:{TILE[1]}:flags=lanczos")
    tile, still = output_dir / f"{look}.mp4", output_dir / f"{look}.webp"
    for quality in range(24, 52):  # the finest that is not too heavy
        ffmpeg("-i", clip, "-vf", cut, "-an", "-c:v", "libx264", "-preset", "veryslow",
               "-crf", quality, "-g", 250, "-pix_fmt", "yuv420p", "-movflags", "+faststart", tile)
        ffmpeg("-i", tile, "-frames:v", 1, first)
        Image.open(first).convert("RGB").save(still, quality=82, method=6)
        weights = tile.stat().st_size, still.stat().st_size
        if weights[0] <= HEAVIEST[0] and weights[1] <= HEAVIEST[1]:
            break
    print(look, quality, *weights)


async def main(output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    for look in LOOKS:
        with tempfile.TemporaryDirectory() as folder:
            await make_tile(look, output_dir, Path(folder))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=MEDIA / "looks")
    asyncio.run(main(parser.parse_args().output_dir))
