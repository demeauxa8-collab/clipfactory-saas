"""One still per delivered clip, for the lists of the app.

The frame shows a face when the clip has one: sharp, large enough, eyes open.
Faces come from Apple's Vision framework, already present on the Mac the worker
runs on (no package, nothing leaves the machine). Anywhere else, or when no face
is found, the sharpest well-exposed frame is used.

A poster is a convenience: any failure is logged and the clip is delivered.
"""

from __future__ import annotations

import asyncio
import io
import json
import math
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

import structlog
from PIL import Image, ImageFilter, ImageOps, ImageStat

from ..settings import get_settings
from ..storage import upload_file
from .ffmpeg import FFmpegError, _run, probe_duration_seconds

log = structlog.get_logger()

WIDTH, HEIGHT = 360, 640
MAX_BYTES = 60_000
SAMPLES = 24
# The hook and the first cut live at the start, fades and end cards at the end.
EDGE_SHARE = 0.06
DECODE_TIMEOUT_SECONDS = 40.0
FACES_TIMEOUT_SECONDS = 20.0

FULL_SIZE_FACE = 0.24  # share of the width from which a face reads at 40 pixels

# Reads image paths, prints the faces of each one: capture quality, width and
# centre as shares of the image, and whether an eye is closed (null: unknown).
_FACES_SCRIPT = """
ObjC.import('Foundation'); ObjC.import('Vision'); ObjC.import('CoreImage');
var detector = $.CIDetector.detectorOfTypeContextOptions(
  $.CIDetectorTypeFace, $(), $({CIDetectorAccuracy: 'CIDetectorAccuracyHigh'}));
function blinks(url) {
  var image = $.CIImage.imageWithContentsOfURL(url);
  var found = detector.featuresInImageOptions(image, $({CIDetectorEyeBlink: true})), out = [];
  for (var i = 0; i < found.count; i++) {
    var face = found.objectAtIndex(i), box = face.bounds;
    out.push({center: (box.origin.x + box.size.width / 2) / image.extent.size.width,
              closed: !!(face.leftEyeClosed || face.rightEyeClosed)});
  }
  return out;
}
function run(paths) {
  return JSON.stringify(paths.map(function (path) {
    var url = $.NSURL.fileURLWithPath(path);
    var request = $.VNDetectFaceCaptureQualityRequest.alloc.init;
    var handler = $.VNImageRequestHandler.alloc.initWithURLOptions(url, $());
    if (!handler.performRequestsError($([request]), null) || !request.results.count) return [];
    var eyes = blinks(url), faces = [];
    for (var i = 0; i < request.results.count; i++) {
      var face = request.results.objectAtIndex(i), box = face.boundingBox;
      var center = box.origin.x + box.size.width / 2;
      var match = eyes.filter(function (e) {
        return Math.abs(e.center - center) < box.size.width / 2;
      })[0];
      faces.push({quality: ObjC.unwrap(face.faceCaptureQuality), width: box.size.width,
                  center: center, eyes_closed: match ? match.closed : null});
    }
    return faces;
  }));
}
"""


@dataclass(frozen=True)
class Face:
    quality: float
    width: float
    center: float
    eyes_closed: bool | None


async def upload_poster(clip_path: str, clip_key: str) -> int:
    """Store ``<clip>.jpg`` next to the MP4. Returns the bytes stored, 0 without a poster."""
    key = clip_key.removesuffix(".mp4") + ".jpg"
    try:
        with tempfile.TemporaryDirectory(prefix="poster-") as folder:
            poster = Path(folder) / "poster.jpg"
            poster.write_bytes(await make_poster(clip_path, Path(folder)))
            return await asyncio.to_thread(upload_file, str(poster), key, "image/jpeg")
    except Exception as exc:
        log.warning("poster.skipped", key=key, error=f"{type(exc).__name__}: {exc}"[:200])
        return 0


async def make_poster(clip_path: str, folder: Path) -> bytes:
    """The poster of a rendered clip, as a 360x640 JPEG under 60 KB."""
    frames = await _sample(clip_path, folder)
    faces = await _faces(frames)
    return await asyncio.to_thread(_pick_and_encode, frames, faces)


async def _sample(clip_path: str, folder: Path) -> list[Path]:
    duration = await probe_duration_seconds(clip_path)
    margin = duration * EDGE_SHARE
    span = max(0.04, duration - 2 * margin)
    code, _, err = await _run(
        [
            get_settings().ffmpeg_bin, "-hide_banner", "-loglevel", "error", "-y",
            "-ss", f"{margin:.3f}", "-t", f"{span:.3f}", "-i", clip_path, "-an",
            "-vf", f"fps={SAMPLES / span:.6f},scale={WIDTH * 2}:-2:flags=area",
            "-frames:v", str(SAMPLES), "-q:v", "2", str(folder / "frame-%02d.jpg"),
        ],
        timeout_seconds=DECODE_TIMEOUT_SECONDS,
    )
    frames = sorted(folder.glob("frame-*.jpg"))
    if not frames:
        raise FFmpegError(f"no frame to choose from (exit {code}): {err.strip()[:160]}")
    return frames


async def _faces(frames: list[Path]) -> list[list[Face]]:
    """Faces per frame; empty lists where Vision is missing or fails."""
    nothing: list[list[Face]] = [[] for _ in frames]
    if sys.platform != "darwin":
        return nothing
    try:
        code, out, err = await _run(
            ["/usr/bin/osascript", "-l", "JavaScript", "-e", _FACES_SCRIPT, *map(str, frames)],
            timeout_seconds=FACES_TIMEOUT_SECONDS,
        )
        if code != 0:
            raise FFmpegError(err.strip()[-160:])
        found = [[Face(**face) for face in faces] for faces in json.loads(out)]
    except (FFmpegError, ValueError, TypeError) as exc:
        log.warning("poster.faces_unavailable", error=str(exc)[-200:])
        return nothing
    return found if len(found) == len(frames) else nothing


def _pick_and_encode(frames: list[Path], faces: list[list[Face]]) -> bytes:
    best, best_score = frames[0], -math.inf
    sharpness = [_sharpness(frame) for frame in frames]
    sharpest = max(value for value, _ in sharpness) or 1.0
    for frame, found, (sharp, exposed) in zip(frames, faces, sharpness, strict=True):
        score = exposed * (sharp / sharpest + 3.0 * max(map(face_score, found), default=0.0))
        if score > best_score:
            best, best_score = frame, score
    with Image.open(best) as image:
        return encode(image)


def face_score(face: Face) -> float:
    """0 to 1: Vision's capture quality (blur, pose, light), size, eyes, place in the frame."""
    size = min(1.0, face.width / FULL_SIZE_FACE)
    eyes = {False: 1.0, None: 0.8, True: 0.3}[face.eyes_closed]
    centered = 1.0 - 0.5 * min(1.0, abs(face.center - 0.5) * 2)
    return max(0.0, min(1.0, face.quality)) * size * eyes * centered


def _sharpness(frame: Path) -> tuple[float, float]:
    """(edge energy, exposure from 0 to 1): a black, blown or flat frame is worth nothing."""
    with Image.open(frame) as image:
        grey = image.convert("L").resize((WIDTH, HEIGHT))
    light = ImageStat.Stat(grey)
    mean, spread = light.mean[0], light.stddev[0]
    exposed = min(1.0, mean / 45, (255 - mean) / 45) * min(1.0, spread / 25)
    edges = ImageStat.Stat(grey.filter(ImageFilter.FIND_EDGES))
    return edges.stddev[0], max(0.0, exposed)


def encode(image: Image.Image) -> bytes:
    """Crop to 9:16, then lower the quality until the file is under the limit."""
    poster = ImageOps.fit(image.convert("RGB"), (WIDTH, HEIGHT), Image.Resampling.LANCZOS)
    for quality in (84, 76, 68, 58, 46, 34, 20):
        buffer = io.BytesIO()
        poster.save(buffer, "JPEG", quality=quality, optimize=True, progressive=True)
        if buffer.tell() < MAX_BYTES:
            return buffer.getvalue()
    raise ValueError(f"poster over {MAX_BYTES} bytes at the lowest quality")
