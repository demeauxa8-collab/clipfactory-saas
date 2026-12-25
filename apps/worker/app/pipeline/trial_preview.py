"""The copy of a clip that an account on the trial watches.

The API never signs the clip itself before a payment (``routers/clips.py``): a link that
plays a file also saves it. This copy is what the trial shows instead, whole but smaller,
with our name across the middle of the picture, where no crop removes it.
"""

from __future__ import annotations

from pathlib import Path

from ..settings import get_settings
from .ffmpeg import FFmpegError, _escape_subtitles_filter_path, _run

MARK_ASS = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920

[V4+ Styles]
Format: Name,Fontname,Fontsize,PrimaryColour,OutlineColour,Bold,BorderStyle,Outline,Alignment
Style: Mark,Inter,96,&H80FFFFFF,&HA0000000,-1,1,2,5

[Events]
Format: Start, End, Style, Text
Dialogue: 0:00:00.00,9:59:59.99,Mark,clipsfactory.app
"""


async def render_trial_preview(clip_path: str, preview_path: str) -> None:
    mark = Path(preview_path).with_suffix(".ass")
    mark.write_text(MARK_ASS, encoding="utf-8")
    code, _, err = await _run([
        get_settings().ffmpeg_bin, "-hide_banner", "-loglevel", "error", "-y", "-i", clip_path,
        "-vf", f"scale=720:1280,subtitles='{_escape_subtitles_filter_path(str(mark))}'",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", preview_path,
    ])
    if code != 0:
        raise FFmpegError(f"trial preview failed: {err.strip()[-200:]}")
