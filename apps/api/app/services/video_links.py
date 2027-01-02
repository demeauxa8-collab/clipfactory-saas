"""One address per video: what a shared link carries behind it (who shared it, from which second)
does not make another video."""

from __future__ import annotations

import re
from urllib.parse import parse_qs, urlparse

YOUTUBE_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "music.youtube.com",
    "studio.youtube.com",
    "youtu.be",
}


def youtube_id(url: str) -> str | None:
    """None for a channel, a playlist, or another site."""
    try:
        parsed = urlparse(url)
    except ValueError:  # brackets that hold no address
        return None
    if parsed.hostname not in YOUTUBE_HOSTS or parsed.username or parsed.password:
        return None
    path = [part for part in parsed.path.split("/") if part]
    video = ""
    if parsed.hostname == "youtu.be" and len(path) == 1:
        video = path[0]
    elif parsed.hostname == "studio.youtube.com":
        # The address bar of whoever made the video: /video/<id>/edit, /video/<id>/analytics.
        video = path[1] if path[:1] == ["video"] and len(path) > 1 else ""
    elif parsed.path == "/watch":
        video = parse_qs(parsed.query).get("v", [""])[0]
    elif len(path) == 2 and path[0] in {"shorts", "live", "embed"}:
        video = path[1]
    return video if re.fullmatch(r"[A-Za-z0-9_-]{11}", video) else None


def plain(url: str) -> str | None:
    """The address the worker downloads, None for anything but one video."""
    video = youtube_id(url)
    return f"https://www.youtube.com/watch?v={video}" if video else None


def short(url: str) -> str:
    """How people know a video whose title nobody has read yet."""
    video = youtube_id(url)
    if video:
        return f"youtu.be/{video}"
    parsed = urlparse(url)
    return f"{(parsed.hostname or '').removeprefix('www.')}{parsed.path.rstrip('/')}"[:80]
