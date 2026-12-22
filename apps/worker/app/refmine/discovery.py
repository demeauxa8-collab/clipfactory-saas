"""Niche discovery on the YouTube Data API, then a cheap scroll of each account.

1. ``search.list`` per niche query, twice: most viewed and most relevant short videos
   published in the window (100 units per call).
2. ``videos.list`` and ``channels.list`` for everything found (1 unit per 50).
3. The recent uploads of every channel that posted a vertical short in the niche
   (``playlistItems.list``, 1 unit per 50), so each account's ordinary clips are
   measured too: that is what makes "this one did well" meaningful.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from .store import ResearchStore
from .youtube_api import YouTubeApiError, YouTubeDataApi


@dataclass(frozen=True)
class Query:
    text: str
    niche: str


_FR = frozenset(
    "le la les un une des du de et est pas que qui pour dans sur avec ce cette mon ma mes "
    "ton ta tes son sa ses il elle ils on nous vous je tu c'est j'ai n'est qu'il comment "
    "pourquoi quand tout tous fait faire être avoir plus moins argent vie jamais toujours".split()
)
_EN = frozenset(
    "the a an and is are was were to of in on for with this that my your his her it you i "
    "we they how why when what never always money life do does make be have".split()
)


def french_score(text: str) -> float:
    """Share of recognised function words that are French, plus accented letters."""
    folded = unicodedata.normalize("NFKC", text).casefold().replace("\u2019", "'")
    words = re.findall(r"[\w']+", folded)
    fr = sum(w in _FR for w in words) + 2 * len(re.findall(r"[éèêàçùâîôû]", folded))
    en = sum(w in _EN for w in words)
    if fr + en == 0:
        return 0.5
    return fr / (fr + en)


def is_french(audio_language: str | None, title: str, description: str = "") -> bool:
    if audio_language:
        return audio_language.lower().startswith("fr")
    return french_score(f"{title} {description[:300]}") >= 0.6


def discover(
    api: YouTubeDataApi,
    store: ResearchStore,
    queries: list[Query],
    *,
    run_id: str,
    published_after: str,
    orders: tuple[str, ...] = ("viewCount", "relevance"),
    pages: int = 1,
    uploads_per_channel: int = 50,
    max_short_s: float = 180,
    log=print,
) -> dict[str, int]:
    found: dict[str, list[tuple[str, str, str, int]]] = {}
    for query in queries:
        for order in orders:
            token = None
            for page in range(pages):
                hits, token = api.search(
                    query.text, order=order, published_after=published_after, page_token=token
                )
                store.add_discoveries(
                    (
                        (
                            h.video_id,
                            query.niche,
                            query.text,
                            f"search:{order}",
                            page * 50 + h.position,
                        )
                        for h in hits
                    ),
                    run_id,
                )
                for h in hits:
                    found.setdefault(h.video_id, []).append(
                        (query.niche, query.text, order, h.position)
                    )
                log({"query": query.text, "order": order, "page": page, "hits": len(hits)})
                if not token:
                    break
    videos = api.videos(found)
    store.upsert_videos(videos, run_id)
    channel_ids = sorted({v.channel_id for v in videos})
    channels = api.channels(channel_ids)
    store.upsert_channels(channels, run_id)
    # Scroll the accounts that posted at least one vertical short found in a niche.
    posting = {
        v.channel_id: found[v.video_id][0]
        for v in videos
        if v.vertical and v.duration_s <= max_short_s
    }
    scrolled = 0
    extra: list[str] = []
    origin_of: dict[str, tuple[str, str]] = {}
    for channel in channels:
        if channel.channel_id not in posting or not channel.uploads_playlist:
            continue
        try:
            ids = api.recent_uploads(channel.uploads_playlist, uploads_per_channel)
        except YouTubeApiError as exc:
            if "unit_budget" in str(exc):
                raise
            continue  # a deleted or private uploads playlist
        scrolled += 1
        niche, query_text, _, _ = posting[channel.channel_id]
        for video_id in ids:
            if video_id not in found:
                extra.append(video_id)
                origin_of.setdefault(video_id, (niche, query_text))
    extra_videos = api.videos(extra)
    store.upsert_videos(extra_videos, run_id)
    store.add_discoveries(
        ((v.video_id, *origin_of[v.video_id], "channel_feed", None) for v in extra_videos),
        run_id,
    )
    return {
        "search_hits": sum(len(v) for v in found.values()),
        "unique_search_videos": len(found),
        "videos_with_stats": len(videos),
        "channels": len(channels),
        "channels_scrolled": scrolled,
        "feed_videos": len(extra_videos),
        "units": api.units_used,
    }


def snapshot(
    api: YouTubeDataApi, store: ResearchStore, *, run_id: str, log=print
) -> dict[str, int]:
    """Daily measurement of every tracked video and channel (about 1 unit per 50)."""
    videos = api.videos(store.tracked_video_ids())
    store.upsert_videos(videos, run_id)
    channels = api.channels(store.tracked_channel_ids())
    store.upsert_channels(channels, run_id)
    result = {"videos": len(videos), "channels": len(channels), "units": api.units_used}
    log(result)
    return result


class YtDlpCaptions:
    """Original-language automatic captions (json3) via yt-dlp. Never downloads media.

    The Data API only serves captions to the video owner (OAuth), so this stays on
    yt-dlp; it is used for the small reliability check of the model readings.
    """

    def __init__(self, sleep_s: float = 0.6) -> None:
        import yt_dlp  # optional for unit tests

        self._yt_dlp = yt_dlp
        self._sleep_s = sleep_s

    def fetch(self, video_id: str, lang: str, folder: Path) -> Path | None:
        import time

        folder.mkdir(parents=True, exist_ok=True)
        params = {
            "quiet": True,
            "no_warnings": True,
            "skip_download": True,
            "ignore_no_formats_error": True,
            "writeautomaticsub": True,
            "subtitleslangs": [f"{lang}-orig", lang],
            "subtitlesformat": "json3",
            "outtmpl": str(folder / "%(id)s.%(ext)s"),
        }
        with self._yt_dlp.YoutubeDL(params) as ydl:
            try:
                ydl.download([f"https://www.youtube.com/shorts/{video_id}"])
            except self._yt_dlp.utils.DownloadError:
                return None
        time.sleep(self._sleep_s)
        for suffix in (f"{lang}-orig", lang):
            path = folder / f"{video_id}.{suffix}.json3"
            if path.is_file():
                return path
        return None
