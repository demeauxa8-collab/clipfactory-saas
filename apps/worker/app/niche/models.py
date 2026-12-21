from __future__ import annotations

import ipaddress
import re
import unicodedata
from datetime import UTC, datetime, timedelta
from typing import Literal
from urllib.parse import urlsplit, urlunsplit
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator, model_validator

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
    "norms",
    "sensitive",
)


class ResearchError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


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
    kind: Literal["youtube_video", "web_page"]
    url: str
    title: str = Field(max_length=500)
    channel: str | None = Field(default=None, max_length=200)
    published_at: datetime | None = None
    metrics: dict[str, StrictInt] = Field(default_factory=dict)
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
        allowed = {"view_count", "like_count", "comment_count", "duration_seconds"}
        if set(self.metrics) - allowed or any(
            type(v) is not int or v < 0 for v in self.metrics.values()
        ):
            raise ValueError("invalid API metrics")
        if self.kind == "web_page" and self.metrics:
            raise ValueError("web pages do not provide verified metrics")
        return self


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
