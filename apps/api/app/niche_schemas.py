from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ResearchCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lang: Literal["fr", "en"] = "fr"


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
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    expires_at: datetime


class EvidenceOut(BaseModel):
    id: UUID
    kind: Literal["youtube_video", "web_page"]
    url: str
    title: str
    channel: str | None
    published_at: datetime | None
    metrics: dict[str, int]
    fetched_at: datetime
    expires_at: datetime
    excerpt: str


class ResearchDetailOut(ResearchRunOut):
    profile: dict[str, Any] | None
    evidence: list[EvidenceOut]
