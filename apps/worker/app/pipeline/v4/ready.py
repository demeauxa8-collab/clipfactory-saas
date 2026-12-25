"""What this machine needs before the editor takes the video of a customer.

The face tool is compiled on each Mac (scripts/build_native.sh) and git does not carry it: a worker
that starts without it, or with the one of an older version, would find out at its first video.
"""

from __future__ import annotations

from pathlib import Path

from ...settings import Settings
from ..ffmpeg import _run

_SOURCE = Path(__file__).resolve().parents[3] / "native" / "facemap" / "main.swift"
_TO_DO = "run apps/worker/scripts/build_native.sh"


async def require_face_tool(settings: Settings, source: Path = _SOURCE) -> None:
    """Raises RuntimeError, with what to do, when the editor could not see who is in the picture."""
    tool = Path(settings.facemap_bin)
    if not tool.is_file():
        raise RuntimeError(f"no face tool at {tool}: {_TO_DO}")
    if tool.stat().st_mtime < source.stat().st_mtime:  # the rule of the build script
        raise RuntimeError(f"the face tool is older than its source: {_TO_DO}")
    code, _, errors = await _run([str(tool), "--check"], timeout_seconds=60)
    if code:
        raise RuntimeError(f"the face tool cannot work in this session: {errors.strip()[-200:]}")
