"""Pure helpers of the doctor, importable without its environment side effects."""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

# OpenAI announced the retirement of whisper-1 for this date.
WHISPER_1_RETIREMENT = date(2027, 2, 26)
YT_DLP_MAX_AGE_DAYS = 30


class CheckError(RuntimeError):
    """An intentionally safe, user-facing reason with no credentials."""


def web_origin(url: str) -> str:
    """scheme://host[:port] of a configured web URL (paths and slashes dropped)."""
    parts = urlsplit((url or "").strip())
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise CheckError("WEB_BASE_URL is not an absolute http(s) URL")
    return f"{parts.scheme}://{parts.netloc}"


def yt_dlp_release_date(version: str) -> date:
    """yt-dlp versions are release dates: 2026.12.12 (or 2026.12.18.232715 nightly)."""
    match = re.match(r"^(\d{4})\.(\d{1,2})\.(\d{1,2})", (version or "").strip())
    if match is None:
        raise CheckError(f"unreadable yt-dlp version {version!r}")
    return date(int(match[1]), int(match[2]), int(match[3]))


def pinned_yt_dlp_version(requirements_lock: Path) -> str | None:
    for line in requirements_lock.read_text().splitlines():
        if line.startswith("yt-dlp=="):
            return line.split("==", 1)[1].split(";", 1)[0].strip()
    return None


def yt_dlp_freshness(
    version: str, *, today: date, pinned: str | None, max_age_days: int = YT_DLP_MAX_AGE_DAYS
) -> str:
    """Human detail for the doctor; contains "WARN" when the binary needs attention."""
    age = (today - yt_dlp_release_date(version)).days
    warnings = []
    if age > max_age_days:
        warnings.append(f"older than {max_age_days} days, YouTube breaks old releases")
    if pinned and version != pinned:
        warnings.append(f"requirements.lock pins {pinned}")
    detail = f"{version} ({age} days old)"
    return detail + (" WARN: " + "; ".join(warnings) if warnings else "")


def face_map_state(tool: Path, run: Callable[..., str]) -> str:
    """Detail for the doctor. The worker does without this tool, so it only warns."""
    without = "clips are framed without it"
    if not tool.is_file():
        return f"WARN: not built (apps/worker/scripts/build_native.sh), {without}"
    try:
        return run(str(tool), "--check").strip()
    except Exception:  # noqa: BLE001 - whatever the reason, the answer is the same
        return f"WARN: built but Vision does not answer, {without}"
