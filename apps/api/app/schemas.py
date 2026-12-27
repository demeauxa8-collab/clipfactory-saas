from __future__ import annotations

import json
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    HttpUrl,
    StringConstraints,
)

JobStatus = Literal[
    "queued",
    "downloading",
    "transcribing",
    "analyzing",
    "rendering",
    "completed",
    "failed",
    "canceled",
]

FeedbackKind = Literal["good", "bad"]


# =============================================================
# Profile, subscription, credits
# =============================================================


class Profile(BaseModel):
    user_id: str
    email: str
    full_name: str | None = None


class SubscriptionInfo(BaseModel):
    plan_code: str
    status: str
    current_period_end: datetime | None = None
    cancel_at_period_end: bool = False


class CreditBalance(BaseModel):
    balance: int


AppTheme = Literal["blanc", "encre", "petrole", "montage"]


class ThemeUpdate(BaseModel):
    """The only field of a profile the app may write. Anything else is refused."""

    model_config = ConfigDict(extra="forbid")

    theme: AppTheme
    # shown: the question appeared; dismissed: closed without choosing.
    source: Literal["shown", "first_run", "dismissed", "menu"]


class ThemeSaved(BaseModel):
    saved: bool


class MeResponse(BaseModel):
    profile: Profile
    subscription: SubscriptionInfo | None = None
    credits: CreditBalance


# =============================================================
# Auth abuse protection
# =============================================================


class TurnstileVerifyRequest(BaseModel):
    token: str = Field(min_length=1, max_length=4096)


class TurnstileVerifyResponse(BaseModel):
    ok: bool


# =============================================================
# Campaigns
# =============================================================


def _at_most(letters: int) -> AfterValidator:
    """For a list or a dictionary whose parts are free: how long it is once written."""

    def short(said: Any) -> Any:
        if len(json.dumps(said, ensure_ascii=False)) > letters:
            raise ValueError(f"{letters} letters at most")
        return said

    return AfterValidator(short)


# The form of the site takes 400 letters for the first list and 2,000 for the second.
FreeList = Annotated[list[str], _at_most(8000)]


class CampaignCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    audience: str = Field(default="", max_length=400)
    niche: str = Field(default="", max_length=120)
    tone: str = Field(default="", max_length=120)
    goal: str = Field(default="", max_length=400)
    avoid_topics: FreeList = Field(default_factory=list)
    example_hooks: FreeList = Field(default_factory=list)


class Campaign(BaseModel):
    id: str
    name: str
    audience: str
    niche: str
    tone: str
    goal: str
    avoid_topics: list[str]
    example_hooks: list[str]
    # "video": made for a video sent without a campaign, and named after it.
    origin: Literal["owner", "video"]
    created_at: datetime


# =============================================================
# Jobs
# =============================================================


# How everything is written on the clips of a video: the looks the worker knows
# (pipeline/tracks/looks.py), and the only ones the column takes.
Look = Literal["brut", "etiquettes", "surligne"]


class JobCreate(BaseModel):
    campaign_id: str | None = None  # without one, the video gets its own
    source_url: HttpUrl
    target_clip_count: int = Field(default=3, ge=1, le=3)
    look: Look | None = None  # without one, the worker takes its default


class JobOut(BaseModel):
    id: str
    campaign_id: str | None = None
    series_id: str | None = None
    series_position: int | None = None
    source_url: str
    # Read on the page of the video once its turn has come.
    source_title: str | None = None
    source_channel: str | None = None
    target_clip_count: int
    look: Look | None = None  # None: nobody chose
    status: JobStatus
    current_step: str | None = None
    duration_seconds: int | None = None
    # Clips this video can expect: fewer than target_clip_count when the account has fewer left.
    credits_estimated: int
    # Clips it delivered.
    credits_charged: int | None = None
    error_code: str | None = None
    error_message: str | None = None
    failed_step: str | None = None
    retry_count: int = 0
    transcription_cost_cents: int | None = None
    analysis_tokens: int | None = None
    vision_frames_count: int | None = None
    render_seconds: int | None = None
    storage_bytes: int | None = None
    total_cost_estimate_cents: int | None = None
    queued_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None


class DossierFact(BaseModel):
    says: str = Field(min_length=1, max_length=260)


class DossierPerson(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    role: Literal["host", "guest", "other"] = "other"
    voice: str = Field(default="", max_length=60)  # what the map of the video calls them
    known_for: str = Field(default="", max_length=90)
    facts: list[DossierFact] = Field(default_factory=list, max_length=5)


class DossierChanges(BaseModel):
    """What the owner of a video puts right in what was found about it. The limits are those of
    the worker (pipeline/v4/campaign.py); a field left out stays as it was."""

    people: list[DossierPerson] | None = Field(default=None, max_length=5)
    stars: list[Annotated[str, Field(min_length=1, max_length=60)]] | None = Field(
        default=None, max_length=2
    )
    audience: str | None = Field(default=None, max_length=400)
    words: list[Annotated[str, Field(min_length=1, max_length=40)]] | None = Field(
        default=None, max_length=12
    )
    avoid: list[Annotated[str, Field(min_length=1, max_length=260)]] | None = Field(
        default=None, max_length=8
    )


class SeriesCreate(BaseModel):
    campaign_id: str | None = None
    source_urls: list[HttpUrl] = Field(min_length=2, max_length=5)
    target_clip_count: int = Field(default=3, ge=1, le=3)
    look: Look | None = None  # of every video of the series


class SeriesOut(BaseModel):
    id: str
    campaign_id: str
    created_at: datetime
    jobs: list[JobOut]


# =============================================================
# Clips
# =============================================================


SegmentRole = Literal["setup", "transition", "payoff", "single"]
VERSIONS_MAX = 9  # of one clip; the editor makes two


class ClipSegment(BaseModel):
    role: SegmentRole = "single"
    start: float
    end: float
    transcript_excerpt: str = ""


class ClipVersion(BaseModel):
    """One of the ways a clip was edited. The first one is recommended."""

    number: int  # from 1
    hook_text: str | None = None  # the text at the top of the picture
    other_texts: list[str] = Field(default_factory=list)
    opens_on: str = ""
    rationale: str | None = None
    transcript_excerpt: str | None = None
    start_seconds: float
    end_seconds: float
    rendered_duration_seconds: float
    segments: list[ClipSegment] = Field(default_factory=list)


class ClipOut(BaseModel):
    """The clip in the version in use: the chosen one, the first one until then."""

    id: str
    job_id: str
    idx: int
    title: str | None = None
    hook_text: str | None = None
    rationale: str | None = None
    visual_summary: str | None = None
    transcript_excerpt: str | None = None
    start_seconds: float
    end_seconds: float
    duration_seconds: float
    rendered_duration_seconds: float | None = None
    segments: list[ClipSegment] = Field(default_factory=list)
    score_total: int | None = None
    score_breakdown: dict[str, int] | None = None
    width: int
    height: int
    versions: list[ClipVersion] = Field(default_factory=list)  # none on older clips
    chosen_version: int | None = None


class ClipVersionChoice(BaseModel):
    version: int = Field(ge=1, le=VERSIONS_MAX)


class ClipDownloadUrl(BaseModel):
    url: str
    expires_in_seconds: int


class ClipPreviewUrl(BaseModel):
    url: str
    # What to show while the film loads. A clip without a still has nothing at this address.
    poster_url: str
    expires_in_seconds: int


class JobWaiting(BaseModel):
    """What a queued video is waiting for."""

    ahead: int  # videos that go first, the one being made included
    service: Literal["ready", "paused", "silent"]


class ClipPoster(BaseModel):
    clip_id: UUID
    # null: the clip was made before posters existed, or its poster failed.
    poster_url: str | None
    # The still of its other version; null when it has one version only.
    other_url: str | None = None


class ClipPosters(BaseModel):
    posters: list[ClipPoster]
    expires_in_seconds: int


class JobWithClips(BaseModel):
    job: JobOut
    clips: list[ClipOut]
    waiting: JobWaiting | None = None


# =============================================================
# Feedback
# =============================================================


class FeedbackCreate(BaseModel):
    kind: FeedbackKind
    note: str | None = Field(default=None, max_length=500)


class Feedback(BaseModel):
    id: str
    clip_id: str
    kind: FeedbackKind
    note: str | None
    created_at: datetime


# =============================================================
# Reports
# =============================================================


def _storable(said: object) -> object:
    """Without what PostgreSQL refuses to keep: a NUL, or the half of an emoji cut in two."""
    if isinstance(said, str):
        return said.replace("\x00", "").encode("utf-8", "ignore").decode("utf-8")
    return said


ShortWord = Annotated[str, StringConstraints(max_length=40), BeforeValidator(_storable)]
ShownError = Annotated[str, StringConstraints(max_length=200), BeforeValidator(_storable)]


class ReportScene(BaseModel):
    """What the screen was like, as the browser of the customer tells it."""

    model_config = ConfigDict(extra="forbid")

    width: int | None = Field(default=None, ge=0, le=100_000)
    height: int | None = Field(default=None, ge=0, le=100_000)
    locale: ShortWord | None = None
    theme: ShortWord | None = None
    error: ShownError | None = None
    version: ShortWord | None = None


class ReportCreate(BaseModel):
    """Something is wrong, said by a customer. Anything else is refused."""

    model_config = ConfigDict(extra="forbid")

    message: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=3, max_length=2000),
        BeforeValidator(_storable),
    ]
    # The path alone: what follows a "?" may open a session, and has no place here.
    page: Annotated[
        str,
        StringConstraints(pattern=r"^/[^?#\s]*$", max_length=200),
        BeforeValidator(_storable),
    ]
    clip_id: UUID | None = None
    job_id: UUID | None = None
    seen: ReportScene | None = None


class ReportReceived(BaseModel):
    received: Literal[True] = True


# =============================================================
# Billing
# =============================================================


class CheckoutCreate(BaseModel):
    plan_code: Literal["starter", "pro"] = "starter"
    # Language of the app, used for the consent sentence shown in Checkout.
    locale: Literal["fr", "en"] = "fr"


class CheckoutResponse(BaseModel):
    checkout_url: str


class PortalResponse(BaseModel):
    portal_url: str


class BillingSyncResponse(BaseModel):
    active: bool
    changed: bool


# =============================================================
# Analytics
# =============================================================


class EventIn(BaseModel):
    event: str = Field(min_length=1, max_length=120)
    # The longest of the site, an error, has less than a thousand letters.
    properties: Annotated[dict[str, object], _at_most(4000)] = Field(default_factory=dict)
    path: str | None = Field(default=None, max_length=2048)
    referrer: str | None = Field(default=None, max_length=2048)
    session_id: str | None = Field(default=None, max_length=120)
    anon_id: str | None = Field(default=None, max_length=120)


class EventAck(BaseModel):
    ok: bool = True
