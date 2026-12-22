from __future__ import annotations

import ipaddress
import math
import re
import unicodedata
from datetime import UTC, datetime, timedelta
from typing import Literal
from urllib.parse import parse_qs, urlsplit, urlunsplit
from uuid import UUID, uuid4

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictFloat,
    StrictInt,
    field_validator,
    model_validator,
)

EVIDENCE_TTL = timedelta(days=30)
CATEGORIES = (
    "pains",
    "desires",
    "objections",
    "terms",
    "slang",
    "avoid_terms",
    "working",
    "saturated",
    "emerging",
    "hook_patterns",
    "structures",
    "calls_to_action",
    "norms",
    "sensitive",
)


class ResearchError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def is_share_link(url: str) -> bool:
    """True for a canonical TikTok share link, which redirects once to its video."""
    return url.startswith(
        ("https://vm.tiktok.com/", "https://vt.tiktok.com/", "https://www.tiktok.com/t/")
    )


def inspiration_url(value: str) -> str:
    """Accept individual public videos only; discard tracking parameters.

    The result is rebuilt from a closed list of hosts, never copied from the input.
    ``apps/api/app/niche_schemas.py`` applies the same contract at admission.
    """
    if not isinstance(value, str) or len(value) > 2048 or any(ord(c) < 33 for c in value):
        raise ValueError("invalid inspiration URL")
    parsed = urlsplit(public_url(value))
    host = parsed.hostname.lower()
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
    if host in ("vm.tiktok.com", "vt.tiktok.com"):
        match = re.fullmatch(r"/([A-Za-z0-9]{5,32})/?", parsed.path)
        if match:
            return f"https://{host}/{match[1]}/"
    raise ValueError("expected a TikTok video, Instagram Reel or YouTube Shorts URL")


class SubtitleCue(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    start_seconds: float = Field(ge=0)
    end_seconds: float = Field(gt=0)
    text: str = Field(min_length=1, max_length=400)

    @model_validator(mode="after")
    def ordered(self) -> SubtitleCue:
        if self.end_seconds <= self.start_seconds:
            raise ValueError("subtitle end must follow start")
        return self


class VideoAnalysis(BaseModel):
    """Observed text, never LLM output. Missing captions never become a title quote."""

    model_config = ConfigDict(extra="forbid")
    fetched_at: datetime | None = None
    subtitles_status: Literal["available", "unavailable"] = "unavailable"
    subtitle_language: str | None = Field(default=None, max_length=32)
    subtitle_cues: list[SubtitleCue] = Field(default_factory=list, max_length=60)
    hook_text: str | None = Field(default=None, max_length=400)
    cta_text: str | None = Field(default=None, max_length=400)
    limitations: list[str] = Field(default_factory=list, max_length=10)


def add_view_velocity(metrics: dict, published_at: datetime | None, fetched_at: datetime) -> dict:
    """Average since publication, computed here at collection time, never by the platform.

    The first day counts in full: extrapolating two hours of views to a day would print a
    figure nobody ever observed.
    """
    metrics = {k: v for k, v in metrics.items() if k != "views_per_day"}
    if published_at is not None and published_at < fetched_at and "view_count" in metrics:
        age_days = (fetched_at - published_at).total_seconds() / 86400
        metrics["views_per_day"] = round(metrics["view_count"] / max(age_days, 1), 3)
    return metrics


def normalize_niche(value: str) -> str:
    text = " ".join(unicodedata.normalize("NFKC", value).casefold().split())
    if not text or len(text) > 120 or any(unicodedata.category(c).startswith("C") for c in text):
        raise ValueError("niche must contain between one and 120 printable characters")
    return text


def public_url(value: str) -> str:
    parsed = urlsplit(value)
    host = parsed.hostname or ""
    if parsed.scheme != "https" or not host or parsed.username or parsed.password:
        raise ValueError("expected a public HTTPS source URL")
    if host.lower() == "localhost" or "." not in host or parsed.port not in (None, 443):
        raise ValueError("expected a public HTTPS source URL")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    if address is not None and not address.is_global:
        raise ValueError("private source URL")
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, parsed.query, ""))


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: UUID = Field(default_factory=uuid4)
    kind: Literal["youtube_video", "youtube_short", "tiktok_video", "instagram_reel", "web_page"]
    source: Literal["youtube_api", "exa", "client_inspiration", "third_party"] = "youtube_api"
    provider: str = Field(default="youtube_data_api", min_length=1, max_length=80)
    url: str
    title: str = Field(max_length=500)
    channel: str | None = Field(default=None, max_length=200)
    published_at: datetime | None = None
    metrics: dict[str, StrictInt | StrictFloat] = Field(default_factory=dict)
    analysis: VideoAnalysis = Field(default_factory=VideoAnalysis)
    fetched_at: datetime
    expires_at: datetime
    excerpt: str = Field(max_length=500)
    content_hash: str = Field(pattern=r"^[a-f0-9]{64}$")

    _url = field_validator("url")(public_url)

    @model_validator(mode="after")
    def validate_freshness(self) -> Evidence:
        if self.fetched_at.tzinfo is None or self.expires_at.tzinfo is None:
            raise ValueError("timezone required")
        if not self.fetched_at < self.expires_at <= self.fetched_at + EVIDENCE_TTL:
            raise ValueError("evidence retention exceeds thirty days")
        allowed = {"view_count", "like_count", "comment_count", "duration_seconds", "views_per_day"}
        if set(self.metrics) - allowed or any(
            type(v) not in (int, float)
            or not math.isfinite(v)
            or v < 0
            or (k.endswith("_count") and type(v) is not int)
            for k, v in self.metrics.items()
        ):
            raise ValueError("invalid API metrics")
        if self.kind == "web_page" and self.metrics:
            raise ValueError("web pages do not provide verified metrics")
        if self.published_at is not None and self.published_at.tzinfo is None:
            raise ValueError("publication timezone required")
        return self

    @property
    def platform(self) -> str:
        return {
            "youtube_video": "youtube",
            "youtube_short": "youtube",
            "tiktok_video": "tiktok",
            "instagram_reel": "instagram",
            "web_page": "web",
        }[self.kind]


def parse_date(value: str | None) -> datetime | None:
    if not value:
        return None
    if not isinstance(value, str):
        raise ValueError("invalid publication date")
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        result = result.replace(tzinfo=UTC)
    return result


def duration_seconds(value: str) -> int:
    match = re.fullmatch(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?", value)
    if not match or not any(match.groups()):
        raise ValueError("invalid YouTube duration")
    d, h, m, s = (int(v or 0) for v in match.groups())
    return d * 86400 + h * 3600 + m * 60 + s
