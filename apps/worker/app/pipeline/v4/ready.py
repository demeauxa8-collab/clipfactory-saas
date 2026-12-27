"""What this machine needs before the editor takes the video of a customer.

Two tools are compiled on each Mac (scripts/build_native.sh) and git does not carry them. A worker
that starts without the one that sees faces, or with that of an older version, would find out at its
first video. Without the one that hears when each word is said it would find nothing out: every
video would be cut a little less well.
"""

from __future__ import annotations

from pathlib import Path

import structlog

from ...settings import Settings
from ..ffmpeg import _run

log = structlog.get_logger(__name__)

_SOURCES = Path(__file__).resolve().parents[3] / "native"
_TO_DO = "run apps/worker/scripts/build_native.sh"


async def require_tools(settings: Settings, sources: Path = _SOURCES) -> None:
    """Raises RuntimeError, with what to do, when the editor could not see who is in the picture,
    or hear when each word is said."""
    await _require("face tool", settings.facemap_bin, sources / "facemap" / "main.swift")
    hears = await _require("word tool", settings.wordmap_bin, sources / "wordmap" / "main.swift")
    if "no language" in hears:  # macOS took its models away: no reason to refuse a video
        log.warning("worker.no_speech_model", word_tool=hears, cuts="less precise")


async def _require(name: str, path: str, source: Path) -> str:
    """What the tool answers when it is asked whether it works."""
    tool = Path(path)
    if not tool.is_file():
        raise RuntimeError(f"no {name} at {tool}: {_TO_DO}")
    if tool.stat().st_mtime < source.stat().st_mtime:  # the rule of the build script
        raise RuntimeError(f"the {name} is older than its source: {_TO_DO}")
    code, answer, errors = await _run([str(tool), "--check"], timeout_seconds=60)
    if code:
        raise RuntimeError(f"the {name} cannot work in this session: {errors.strip()[-200:]}")
    return answer.strip()
