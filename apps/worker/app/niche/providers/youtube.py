from __future__ import annotations

import hashlib
import re
from collections import Counter
from datetime import UTC, datetime, timedelta

import httpx

from ..budget import Budget
from ..models import (
    EVIDENCE_TTL,
    Evidence,
    ResearchError,
    add_view_velocity,
    duration_seconds,
    parse_date,
)
from ..settings import NicheSettings
from ..validator import clean_untrusted_text

_REGIONS = {"fr": "FR", "en": "US"}
_STOPWORDS = {
    "fr": frozenset(
        "a à au aux avec chez dans de des du en et la le les ou où par pour qui que sans sur "
        "un une vers".split()
    ),
    "en": frozenset("a an and at by for from in of on or the to with".split()),
}
_LANGUAGE_NAMES = frozenset(
    "français française francais francaise francophone french anglais anglaise anglophone "
    "english".split()
)


def search_terms(niche: str, lang: str) -> str:
    """The niche reduced to its keywords.

    YouTube tries to match every word: connectors and "en français" bring other subjects,
    and hashtags bring tiny videos. ``relevanceLanguage`` already carries the language.
    """
    text = niche.replace("\u2019", "'")
    if lang == "fr":
        text = re.sub(r"\b(?:qu|[cdjlmnst])'", " ", text)
    words = [word.strip("-.'") for word in re.findall(r"[\w&+#.'-]+", text)]
    dropped = {"", *_STOPWORDS[lang], *_LANGUAGE_NAMES}
    return " ".join(word for word in words if word not in dropped) or niche


class YouTubeProvider:
    name = "youtube"

    def __init__(self, settings: NicheSettings, budget: Budget) -> None:
        self.settings = settings
        self.budget = budget
        # How the sample was built. A reader cannot judge a finding without it.
        self.report: dict | None = None

    async def _get(self, client: httpx.AsyncClient, path: str, units: int, **params) -> dict:
        if self.budget.quota_units + units > self.settings.niche_youtube_max_units:
            raise ResearchError("youtube_quota_exceeded", "Research YouTube quota ceiling reached.")
        await self.budget.reserve(0, quota_units=units)
        try:
            response = await client.get(path, params=params)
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
        terms = search_terms(niche, lang)
        since = (datetime.now(UTC) - timedelta(days=self.settings.niche_search_days)).replace(
            microsecond=0
        )
        excluded: Counter[str] = Counter()
        self.report = {
            "query": terms,
            "region": _REGIONS[lang],
            "published_after": since.date().isoformat(),
            "min_views": self.settings.niche_min_views,
            "max_per_channel": self.settings.niche_videos_per_channel,
            "candidates": 0,
            "excluded": excluded,
            "selected": 0,
            "channels": 0,
        }
        async with httpx.AsyncClient(
            base_url=self.settings.niche_youtube_base_url + "/",
            # In a header, never in the URL: httpx logs the URL of every request, and its
            # exceptions quote it.
            headers={"X-Goog-Api-Key": self.settings.youtube_api_key},
            timeout=self.settings.niche_http_timeout_seconds,
        ) as client:
            result = await self._get(
                client,
                "search",
                self.settings.niche_youtube_search_units,
                part="snippet",
                q=terms,
                type="video",
                videoDuration="short",
                relevanceLanguage=lang,
                regionCode=_REGIONS[lang],
                publishedAfter=since.isoformat().replace("+00:00", "Z"),
                maxResults=self.settings.niche_youtube_candidates,
                # "viewCount" returns the biggest videos of the world, whatever the
                # language and almost whatever the subject. Views rank the results below.
                order="relevance",
            )
            ids = list(
                dict.fromkeys(
                    item.get("id", {}).get("videoId", "")
                    for item in result["items"]
                    if isinstance(item, dict) and isinstance(item.get("id"), dict)
                )
            )[: self.settings.niche_youtube_candidates]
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
        evidence, channels = [], {}
        try:
            seen = set()
            for item in details["items"][: self.settings.niche_youtube_candidates]:
                if item["id"] not in ids:
                    raise ValueError("unrequested video")
                if item["id"] in seen:
                    continue
                seen.add(item["id"])
                self.report["candidates"] += 1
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
                if (
                    not 0
                    < metrics["duration_seconds"]
                    <= self.settings.niche_short_max_duration_seconds
                ):
                    excluded["duration"] += 1
                    continue
                # relevanceLanguage is only a preference. Creators declare the language.
                declared = snippet.get("defaultAudioLanguage") or snippet.get("defaultLanguage")
                if declared and declared.split("-")[0].lower() != lang:
                    excluded["language"] += 1
                    continue
                if metrics.get("view_count", 0) < self.settings.niche_min_views:
                    excluded["views"] += 1
                    continue
                published = parse_date(snippet.get("publishedAt"))
                if published and published > now:
                    excluded["unpublished"] += 1
                    continue
                metrics = add_view_velocity(metrics, published, now)
                excerpt = clean_untrusted_text(
                    snippet.get("description", ""), self.settings.niche_excerpt_chars
                )
                channels[f"https://www.youtube.com/shorts/{item['id']}"] = (
                    snippet.get("channelId") or snippet.get("channelTitle") or item["id"]
                )
                evidence.append(
                    Evidence(
                        kind="youtube_short",
                        url=f"https://www.youtube.com/shorts/{item['id']}",
                        title=clean_untrusted_text(snippet["title"], 500),
                        channel=clean_untrusted_text(snippet.get("channelTitle", ""), 200),
                        published_at=published,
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
        selected, per_channel = [], Counter()
        for e in sorted(
            evidence,
            key=lambda e: (e.metrics.get("views_per_day", -1), e.metrics.get("view_count", -1)),
            reverse=True,
        ):
            channel = channels[e.url]
            if per_channel[channel] >= self.settings.niche_videos_per_channel:
                excluded["same_channel"] += 1
            elif len(selected) >= self.settings.niche_max_videos:
                excluded["lower_rank"] += 1
            else:
                per_channel[channel] += 1
                selected.append(e)
        self.report.update(selected=len(selected), channels=len(per_channel))
        return selected
