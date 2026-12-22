import re
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


def canonical_inspiration_url(value: str) -> str:
    """Keep the API boundary consistent with the isolated worker's URL contract."""
    if not isinstance(value, str) or len(value) > 2048:
        raise ValueError("invalid inspiration URL")
    parsed = urlsplit(value)
    if (
        parsed.scheme != "https"
        or parsed.username
        or parsed.password
        or parsed.port not in (None, 443)
        or any(ord(c) < 33 for c in value)
    ):
        raise ValueError("expected a public HTTPS video URL")
    host = (parsed.hostname or "").lower()
    if host in ("youtube.com", "www.youtube.com", "m.youtube.com"):
        match = re.fullmatch(r"/shorts/([A-Za-z0-9_-]{11})/?", parsed.path)
        if match:
            return f"https://www.youtube.com/shorts/{match[1]}"
        ids = parse_qs(parsed.query).get("v", []) if parsed.path == "/watch" else []
        if len(ids) == 1 and re.fullmatch(r"[A-Za-z0-9_-]{11}", ids[0]):
            return f"https://www.youtube.com/shorts/{ids[0]}"
    if host == "youtu.be" and re.fullmatch(r"/[A-Za-z0-9_-]{11}/?", parsed.path):
        return f"https://www.youtube.com/shorts/{parsed.path.strip('/')}"
    if host in ("instagram.com", "www.instagram.com", "instagr.am", "www.instagr.am"):
        match = re.fullmatch(
            r"(?:/[A-Za-z0-9_.]{1,30})?/reels?/([A-Za-z0-9_-]{1,64})/?", parsed.path
        )
        if match:
            return f"https://www.instagram.com/reel/{match[1]}/"
    if host in ("tiktok.com", "www.tiktok.com", "m.tiktok.com"):
        match = re.fullmatch(r"/(@[A-Za-z0-9_.]{1,64})/video/(\d{1,32})/?", parsed.path)
        if match:
            return f"https://www.tiktok.com/{match[1]}/video/{match[2]}"
        match = re.fullmatch(r"/t/([A-Za-z0-9]{5,32})/?", parsed.path)
        if match:
            return f"https://www.tiktok.com/t/{match[1]}/"
    # Share links copied from the TikTok app. The worker follows their single redirect.
    if host in ("vm.tiktok.com", "vt.tiktok.com"):
        match = re.fullmatch(r"/([A-Za-z0-9]{5,32})/?", parsed.path)
        if match:
            return f"https://{host}/{match[1]}/"
    raise ValueError("expected a TikTok video, Instagram Reel or YouTube Shorts URL")


class ResearchCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lang: Literal["fr", "en"] = "fr"
    inspiration_urls: list[str] = Field(default_factory=list, max_length=10)

    @field_validator("inspiration_urls")
    @classmethod
    def valid_inspirations(cls, value: list[str]) -> list[str]:
        if value and not 3 <= len(value) <= 10:
            raise ValueError("provide three to ten distinct inspiration links, or none")
        urls = [canonical_inspiration_url(url) for url in value]
        if len(set(urls)) != len(urls):
            raise ValueError("inspiration links must be distinct")
        return sorted(urls)


class ItemDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item_id: UUID
    decision: Literal["accepted", "rejected"]


class ResearchDecisions(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decisions: list[ItemDecision] = Field(min_length=1, max_length=100)


class ResearchRunOut(BaseModel):
    id: UUID
    campaign_id: UUID
    niche_key: str
    lang: Literal["fr", "en"]
    status: Literal[
        "queued",
        "collecting",
        "synthesizing",
        "completed",
        "partial",
        "failed",
        "interrupted",
        "expired",
    ]
    current_step: str
    cost_usd: Decimal
    max_cost_usd: Decimal
    cost_kind: Literal["reserved_upper_estimate_usd"] = "reserved_upper_estimate_usd"
    youtube_quota_units: int
    error_code: str | None
    error_message: str | None
    cache_hit: bool
    inspiration_urls: list[str] = Field(default_factory=list)
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    expires_at: datetime


class EvidenceOut(BaseModel):
    id: UUID
    kind: Literal["youtube_video", "youtube_short", "tiktok_video", "instagram_reel", "web_page"]
    source: Literal["youtube_api", "exa", "client_inspiration", "third_party"]
    platform: Literal["youtube", "tiktok", "instagram", "web"]
    provider: str
    analysis: dict[str, Any]
    url: str
    title: str
    channel: str | None
    published_at: datetime | None
    metrics: dict[str, int | float]
    fetched_at: datetime
    expires_at: datetime
    excerpt: str


class ResearchDetailOut(ResearchRunOut):
    profile: dict[str, Any] | None
    evidence: list[EvidenceOut]
