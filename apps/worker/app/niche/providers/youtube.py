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
            # Not chained: httpx quotes a header it refuses to send, with the key.
            raise ResearchError(
                "youtube_unavailable", f"YouTube gave no valid response ({type(exc).__name__})."
            ) from None

    async def search(self, niche: str, lang: str) -> list[Evidence]:
        if not self.settings.youtube_api_key:
            raise ResearchError("niche_research_unavailable", "YOUTUBE_API_KEY is required.")
        since = (datetime.now(UTC) - timedelta(days=self.settings.niche_search_days)).replace(
            microsecond=0
        )
        query = {
            "part": "snippet",
            "q": search_terms(niche, lang),
            "type": "video",
            "videoDuration": "short",
            "relevanceLanguage": lang,
            "regionCode": _REGIONS[lang],
            "publishedAfter": since.isoformat().replace("+00:00", "Z"),
            "maxResults": self.settings.niche_youtube_candidates,
            # "viewCount" returns the biggest videos of the world, whatever the language and
            # almost whatever the subject. Views rank the results below.
            "order": "relevance",
        }
        excluded, ranked_out, pages = Counter(), Counter(), []
        found: dict[str, tuple[Evidence, str]] = {}
        selected: list[Evidence] = []
        async with httpx.AsyncClient(
            base_url=self.settings.niche_youtube_base_url + "/",
            # In a header, never in the URL: httpx logs the URL of every request, and its
            # exceptions quote it.
            headers={"X-Goog-Api-Key": self.settings.youtube_api_key},
            timeout=self.settings.niche_http_timeout_seconds,
        ) as client:
            # YouTube answers the same search differently from one call to the next, and most
            # of a page can be unusable. The next page is read only when videos are missing.
            for _page in range(self.settings.niche_youtube_search_pages):
                try:
                    videos, query["pageToken"] = await self._page(client, query, pages)
                    self._keep_usable(videos, lang, found, excluded)
                except ResearchError:
                    if not selected:
                        raise
                    break
                pages.append([video["id"] for video in videos])
                selected, ranked_out = self._select(found)
                if len(selected) >= self.settings.niche_max_videos or not query["pageToken"]:
                    break
        self.report = {
            "query": query["q"],
            "region": query["regionCode"],
            "published_after": since.date().isoformat(),
            "min_views": self.settings.niche_min_views,
            "max_per_channel": self.settings.niche_videos_per_channel,
            "pages": len(pages),
            "candidates": sum(map(len, pages)),
            "excluded": {**excluded, **ranked_out},
            "selected": len(selected),
            "channels": len({found[e.url][1] for e in selected}),
        }
        return selected

    async def _page(
        self, client: httpx.AsyncClient, query: dict, previous: list[list[str]]
    ) -> tuple[list[dict], str | None]:
        """Official details of the new videos of a result page, and the next page's token."""
        result = await self._get(
            client,
            "search",
            self.settings.niche_youtube_search_units,
            **{key: value for key, value in query.items() if value is not None},
        )
        ids = dict.fromkeys(
            item.get("id", {}).get("videoId", "")
            for item in result["items"]
            if isinstance(item, dict) and isinstance(item.get("id"), dict)
        )
        known = {v for page in previous for v in page}
        ids = [v for v in ids if re.fullmatch(r"[A-Za-z0-9_-]{11}", v) and v not in known]
        ids = ids[: self.settings.niche_youtube_candidates]
        token = result.get("nextPageToken")
        token = token if isinstance(token, str) and token else None
        if not ids:
            return [], token
        details = await self._get(
            client,
            "videos",
            self.settings.niche_youtube_video_units,
            part="snippet,statistics,contentDetails",
            id=",".join(ids),
        )
        videos = {v["id"]: v for v in details["items"] if isinstance(v, dict) and v.get("id")}
        return [videos[v] for v in ids if v in videos], token

    def _keep_usable(
        self,
        items: list[dict],
        lang: str,
        found: dict[str, tuple[Evidence, str]],
        excluded: Counter[str],
    ) -> None:
        now = datetime.now(UTC)
        try:
            for item in items:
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
                url = f"https://www.youtube.com/shorts/{item['id']}"
                e = Evidence(
                    kind="youtube_short",
                    url=url,
                    title=clean_untrusted_text(snippet["title"], 500),
                    channel=clean_untrusted_text(snippet.get("channelTitle", ""), 200),
                    published_at=published,
                    metrics=metrics,
                    fetched_at=now,
                    expires_at=now + EVIDENCE_TTL,
                    excerpt=excerpt,
                    content_hash=hashlib.sha256(excerpt.encode()).hexdigest(),
                )
                found[url] = e, snippet.get("channelId") or snippet.get("channelTitle") or url
        except (KeyError, TypeError, ValueError) as exc:
            raise ResearchError(
                "youtube_invalid_response", "YouTube metadata is malformed."
            ) from exc

    def _select(
        self, found: dict[str, tuple[Evidence, str]]
    ) -> tuple[list[Evidence], Counter[str]]:
        """The most viewed per day, a few per channel."""
        selected, per_channel, ranked_out = [], Counter(), Counter()
        for e, channel in sorted(
            found.values(),
            key=lambda pair: (
                pair[0].metrics.get("views_per_day", -1),
                pair[0].metrics.get("view_count", -1),
            ),
            reverse=True,
        ):
            if per_channel[channel] >= self.settings.niche_videos_per_channel:
                ranked_out["same_channel"] += 1
            elif len(selected) >= self.settings.niche_max_videos:
                ranked_out["lower_rank"] += 1
            else:
                per_channel[channel] += 1
                selected.append(e)
        return selected, ranked_out
