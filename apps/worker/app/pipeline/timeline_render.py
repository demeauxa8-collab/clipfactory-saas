"""From a timeline to a delivered MP4, under the same contract as a compiled edit.

``render_timeline_candidate`` does for the four tracks (tracks/) what
``render_prepared_candidate`` does for the EDL: a clip that cannot be delivered raises
``ClipRejected``, the file is measured before it is accepted, and what it is made of is
written next to it. Nothing here runs unless a selection method asks for it by name.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from dataclasses import asdict
from itertools import groupby
from pathlib import Path
from typing import Any

from .audio_assets import AudioAssetError
from .clip_render import ClipRejected, DeliveredClip, file_sha256, write_manifest
from .ffmpeg import FFmpegError, validate_rendered_clip
from .tracks import Timeline, TimelineRefused, read_timeline, render_timeline
from .tracks.render import light_of
from .tracks.timeline import HEIGHT, WIDTH


async def render_timeline_candidate(
    *,
    timeline: dict,
    source: str,
    out_path: str,
    source_sha256: str,
    extra_manifest: dict | None = None,
) -> DeliveredClip:
    """Renders a timeline exactly as described (tracks/README.md) and checks the file.

    ``extra_manifest`` adds evidence of the caller to the sidecar; it can never overwrite
    the keys of the renderer. ``prepared`` is None in what comes back: a timeline has no
    compiled edit.
    """
    output = Path(out_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        line = read_timeline(timeline)
        rendered = await render_timeline(
            line, source=source, out_path=str(output), workdir=str(output.parent),
            own_cameras=True)
        quality = await validate_rendered_clip(
            path=str(output), expected_duration_seconds=line.seconds,
            expected_width=WIDTH, expected_height=HEIGHT, expected_fps=line.fps,
            dark_on_purpose=dark_on_purpose(line),
        )
    except TimelineRefused as exc:
        raise ClipRejected(f"timeline_refused:{exc}") from exc
    except AudioAssetError as exc:
        raise ClipRejected("sound_pack_unavailable") from exc
    except FFmpegError as exc:
        raise ClipRejected(f"render_failed:{exc}") from exc
    if not quality.ok:
        raise ClipRejected("render_qc:" + ",".join(quality.problems))
    digest = await asyncio.to_thread(file_sha256, str(output))
    manifest = {
        "schema_version": "1.0", "renderer": "timeline_tracks_v1",
        "source_sha256": source_sha256, "output_sha256": digest,
        "timeline": _portable(timeline),
        "music_sha256": file_sha256(line.music.file) if line.music else None,
        "pictures": rendered.pictures,
        "technical_qc": asdict(quality),
        "render": {"loudness_lufs": rendered.loudness_lufs, "took_seconds": rendered.took},
    }
    return DeliveredClip(
        None, quality, str(output), write_manifest(output, manifest, extra_manifest),
        quality.duration_seconds or line.seconds, digest,
    )


def dark_on_purpose(line: Timeline) -> list[tuple[float, float]]:
    """When the timeline takes the light of the pictures away, in seconds."""
    found = []
    for dark, run in groupby(enumerate(light_of(line)), key=lambda frame: frame[1] < 1.0):
        if dark:
            frames = [n for n, _ in run]
            found.append((frames[0] / line.fps, (frames[-1] + 1) / line.fps))
    return found


def _portable(timeline: Mapping[str, Any]) -> dict[str, Any]:
    """The timeline as it was given, without the folders of this machine."""
    if not timeline.get("music"):
        return dict(timeline)
    music = timeline["music"]
    return {**timeline, "music": {**music, "file": Path(music["file"]).name}}
