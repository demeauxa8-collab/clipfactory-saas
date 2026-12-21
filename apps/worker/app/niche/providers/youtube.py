from __future__ import annotations

import hashlib
import re
from datetime import UTC, datetime

import httpx

from ..budget import Budget
from ..models import EVIDENCE_TTL, Evidence, ResearchError, duration_seconds, parse_date
from ..settings import NicheSettings


class YouTubeProvider:
    def __init__(self, settings: NicheSettings, budget: Budget) -> None:
        self.settings = settings
        self.budget = budget

    async def _get(self, client: httpx.AsyncClient, path: str, units: int, **params) -> dict:
        if self.budget.quota_units + units > self.settings.niche_youtube_max_units:
            raise ResearchError("youtube_quota_exceeded", "Research YouTube quota ceiling reached.")
        await self.budget.reserve(0, quota_units=units)
        try:
            response = await client.get(
                path, params={**params, "key": self.settings.youtube_api_key}
            )
            self.budget.record_response("youtube", response.content)
            if response.status_code == 429:
                raise ResearchError("youtube_quota_exceeded", "YouTube exhausted its quota.")
            if response.status_code == 403:
                # Never propagate a provider body/URL (it may contain an API key).
                denied = response.json()
                if not isinstance(denied, dict) or not isinstance(denied.get("error", {}), dict):
                    raise ValueError("invalid error response")
                error = denied.get("error", {})
                reasons = {e.get("reason") for e in error.get("errors", []) if isinstance(e, dict)}
                quota = bool(reasons & {"quotaExceeded", "dailyLimitExceeded", "rateLimitExceeded"})
                raise ResearchError(
                    "youtube_quota_exceeded" if quota else "youtube_access_denied",
                    "YouTube denied this request.",
                )
            response.raise_for_status()
            data = response.json()
            if not isinstance(data, dict) or not isinstance(data.get("items"), list):
                raise ValueError("missing items")
            return data
        except (httpx.HTTPError, ValueError) as exc:
            raise ResearchError(
                "youtube_unavailable", "YouTube returned an invalid response."
            ) from exc

    async def search(self, niche: str, lang: str) -> list[Evidence]:
        if not self.settings.youtube_api_key:
            raise ResearchError("niche_research_unavailable", "YOUTUBE_API_KEY is required.")
        async with httpx.AsyncClient(
            base_url=self.settings.niche_youtube_base_url + "/",
            timeout=self.settings.niche_http_timeout_seconds,
        ) as client:
            result = await self._get(
                client,
                "search",
                self.settings.niche_youtube_search_units,
                part="snippet",
                q=niche,
                type="video",
                relevanceLanguage=lang,
                maxResults=self.settings.niche_max_videos,
                order="relevance",
            )
            ids = list(
                dict.fromkeys(
                    item.get("id", {}).get("videoId", "")
                    for item in result["items"]
                    if isinstance(item, dict) and isinstance(item.get("id"), dict)
                )
            )[: self.settings.niche_max_videos]
            ids = [v for v in ids if re.fullmatch(r"[A-Za-z0-9_-]{11}", v)]
            if not ids:
                return []
            details = await self._get(
                client,
                "videos",
                self.settings.niche_youtube_video_units,
                part="snippet,statistics,contentDetails",
                id=",".join(ids),
            )
        now = datetime.now(UTC)
        evidence = []
        try:
            for item in details["items"][: self.settings.niche_max_videos]:
                if item["id"] not in ids:
                    raise ValueError("unrequested video")
                snippet, stats = item["snippet"], item["statistics"]
                if not isinstance(snippet, dict) or not isinstance(stats, dict):
                    raise ValueError("invalid video metadata")
                metrics = {}
                for source, target in (
                    ("viewCount", "view_count"),
                    ("likeCount", "like_count"),
                    ("commentCount", "comment_count"),
                ):
                    if source in stats:
                        if not re.fullmatch(r"\d+", str(stats[source])):
                            raise ValueError("invalid count")
                        metrics[target] = int(stats[source])
                metrics["duration_seconds"] = duration_seconds(item["contentDetails"]["duration"])
                excerpt = snippet.get("description", "")[: self.settings.niche_excerpt_chars]
                evidence.append(
                    Evidence(
                        kind="youtube_video",
                        url=f"https://www.youtube.com/watch?v={item['id']}",
                        title=snippet["title"][:500],
                        channel=snippet.get("channelTitle", "")[:200],
                        published_at=parse_date(snippet.get("publishedAt")),
                        metrics=metrics,
                        fetched_at=now,
                        expires_at=now + EVIDENCE_TTL,
                        excerpt=excerpt,
                        content_hash=hashlib.sha256(excerpt.encode()).hexdigest(),
                    )
                )
        except (KeyError, TypeError, ValueError) as exc:
            raise ResearchError(
                "youtube_invalid_response", "YouTube metadata is malformed."
            ) from exc
        return evidence
