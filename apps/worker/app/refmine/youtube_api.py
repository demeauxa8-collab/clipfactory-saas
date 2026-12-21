"""YouTube Data API v3 client for discovery and daily statistics (quota-aware).

Costs per the API documentation: search.list 100 units per call, videos.list,
channels.list and playlistItems.list 1 unit per call (up to 50 ids or items).
The key is read from an operator-chosen dotenv file and kept in memory only.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Any

import httpx

API_ROOT = "https://www.googleapis.com/youtube/v3/"
UNIT_COST = {"search": 100, "videos": 1, "channels": 1, "playlistItems": 1}
_DURATION = re.compile(
    r"^P(?:(?P<d>\d+)D)?(?:T(?:(?P<h>\d+)H)?(?:(?P<m>\d+)M)?(?:(?P<s>\d+(?:\.\d+)?)S)?)?$"
)


class YouTubeApiError(RuntimeError):
    """Quota exhausted, key refused or malformed answer."""


def parse_duration(value: str) -> float | None:
    """ISO 8601 duration (PT1M44S) to seconds; None when absent or malformed."""
    match = _DURATION.match(value or "")
    if not match or value in ("P", "PT"):
        return None
    parts = {k: float(v) if v else 0.0 for k, v in match.groupdict().items()}
    return parts["d"] * 86_400 + parts["h"] * 3_600 + parts["m"] * 60 + parts["s"]


def _int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


@dataclass(frozen=True)
class SearchHit:
    video_id: str
    channel_id: str
    position: int


@dataclass(frozen=True)
class VideoRecord:
    video_id: str
    channel_id: str
    channel_title: str
    title: str
    description: str
    published_at: str
    duration_s: float
    views: int
    likes: int | None
    comments: int | None
    embed_width: int | None
    embed_height: int | None
    audio_language: str | None
    text_language: str | None
    tags: tuple[str, ...]

    @property
    def vertical(self) -> bool | None:
        if not self.embed_width or not self.embed_height:
            return None
        return self.embed_height > self.embed_width


@dataclass(frozen=True)
class ChannelRecord:
    channel_id: str
    title: str
    country: str | None
    uploads_playlist: str | None
    subscribers: int | None
    subscribers_hidden: bool
    video_count: int | None
    view_count: int | None


def video_from_item(item: dict[str, Any]) -> VideoRecord | None:
    snippet = item.get("snippet") or {}
    stats = item.get("statistics") or {}
    details = item.get("contentDetails") or {}
    player = item.get("player") or {}
    duration = parse_duration(str(details.get("duration") or ""))
    views = _int(stats.get("viewCount"))
    if duration is None or views is None or not snippet.get("publishedAt"):
        return None  # live, premiere or hidden statistics: nothing to rank
    return VideoRecord(
        video_id=str(item["id"]),
        channel_id=str(snippet.get("channelId") or ""),
        channel_title=str(snippet.get("channelTitle") or ""),
        title=str(snippet.get("title") or ""),
        description=str(snippet.get("description") or "")[:2000],
        published_at=str(snippet["publishedAt"]),
        duration_s=duration,
        views=views,
        likes=_int(stats.get("likeCount")),
        comments=_int(stats.get("commentCount")),
        embed_width=_int(player.get("embedWidth")),
        embed_height=_int(player.get("embedHeight")),
        audio_language=snippet.get("defaultAudioLanguage"),
        text_language=snippet.get("defaultLanguage"),
        tags=tuple(str(t) for t in (snippet.get("tags") or [])[:30]),
    )


def channel_from_item(item: dict[str, Any]) -> ChannelRecord:
    snippet = item.get("snippet") or {}
    stats = item.get("statistics") or {}
    playlists = (item.get("contentDetails") or {}).get("relatedPlaylists") or {}
    hidden = bool(stats.get("hiddenSubscriberCount"))
    return ChannelRecord(
        channel_id=str(item["id"]),
        title=str(snippet.get("title") or ""),
        country=snippet.get("country"),
        uploads_playlist=playlists.get("uploads"),
        subscribers=None if hidden else _int(stats.get("subscriberCount")),
        subscribers_hidden=hidden,
        video_count=_int(stats.get("videoCount")),
        view_count=_int(stats.get("viewCount")),
    )


def _chunks(values: Iterable[str], size: int = 50) -> Iterator[list[str]]:
    batch: list[str] = []
    for value in values:
        batch.append(value)
        if len(batch) == size:
            yield batch
            batch = []
    if batch:
        yield batch


class YouTubeDataApi:
    def __init__(
        self,
        api_key: str,
        *,
        unit_budget: int = 9_000,
        timeout_s: float = 30,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not api_key:
            raise YouTubeApiError("empty_key")
        self._key = api_key
        self.unit_budget = unit_budget
        self.units_used = 0
        self._client = httpx.Client(timeout=timeout_s, transport=transport)

    def close(self) -> None:
        self._client.close()

    def _get(self, endpoint: str, params: dict[str, Any]) -> dict[str, Any]:
        cost = UNIT_COST[endpoint]
        if self.units_used + cost > self.unit_budget:
            raise YouTubeApiError(f"unit_budget:{self.unit_budget}:used:{self.units_used}")
        response = self._client.get(API_ROOT + endpoint, params={**params, "key": self._key})
        self.units_used += cost  # failed calls still consume quota
        if response.status_code != 200:
            try:
                reason = response.json()["error"]["errors"][0]["reason"]
            except (ValueError, KeyError, IndexError, TypeError):
                reason = "unknown"
            raise YouTubeApiError(f"http_{response.status_code}:{reason}")
        return response.json()

    def search(
        self,
        query: str,
        *,
        order: str,
        published_after: str,
        region: str = "FR",
        language: str = "fr",
        page_token: str | None = None,
    ) -> tuple[list[SearchHit], str | None]:
        params = {
            "part": "snippet",
            "q": query,
            "type": "video",
            "videoDuration": "short",
            "regionCode": region,
            "relevanceLanguage": language,
            "order": order,
            "publishedAfter": published_after,
            "maxResults": 50,
        }
        if page_token:
            params["pageToken"] = page_token
        data = self._get("search", params)
        hits = []
        for position, item in enumerate(data.get("items") or []):
            video_id = (item.get("id") or {}).get("videoId")
            if video_id:
                channel = (item.get("snippet") or {}).get("channelId") or ""
                hits.append(SearchHit(str(video_id), str(channel), position))
        return hits, data.get("nextPageToken")

    def videos(self, video_ids: Iterable[str]) -> list[VideoRecord]:
        records = []
        for batch in _chunks(dict.fromkeys(video_ids)):
            data = self._get(
                "videos",
                {
                    "part": "snippet,statistics,contentDetails,player",
                    "id": ",".join(batch),
                    "maxHeight": 1280,
                    "maxResults": 50,
                },
            )
            records += [r for r in map(video_from_item, data.get("items") or []) if r]
        return records

    def channels(self, channel_ids: Iterable[str]) -> list[ChannelRecord]:
        records = []
        for batch in _chunks(dict.fromkeys(c for c in channel_ids if c)):
            data = self._get(
                "channels",
                {"part": "snippet,statistics,contentDetails", "id": ",".join(batch)},
            )
            records += [channel_from_item(item) for item in data.get("items") or []]
        return records

    def recent_uploads(self, uploads_playlist: str, limit: int = 50) -> list[str]:
        """Most recent uploads of a channel: the cheap way to scroll an account."""
        ids: list[str] = []
        token = None
        while len(ids) < limit:
            params: dict[str, Any] = {
                "part": "contentDetails",
                "playlistId": uploads_playlist,
                "maxResults": min(50, limit - len(ids)),
            }
            if token:
                params["pageToken"] = token
            data = self._get("playlistItems", params)
            ids += [
                str(item["contentDetails"]["videoId"])
                for item in data.get("items") or []
                if (item.get("contentDetails") or {}).get("videoId")
            ]
            token = data.get("nextPageToken")
            if not token:
                break
        return ids
