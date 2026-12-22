"""Research settings extend the worker settings without changing its pipeline."""

from decimal import Decimal
from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from ..settings import Settings


class NicheOptions(BaseSettings):
    # Without the last option, a missing setting prints its neighbours, the keys, in the log.
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)
    # Off: the process only applies the retention rules. It claims no run, so it can
    # neither spend money nor contact a provider.
    niche_research_enabled: bool = False
    youtube_api_key: str = ""
    exa_api_key: str = ""
    niche_max_cost_usd: Decimal = Field(default=Decimal("0.20"), gt=0, le=10)
    niche_cache_days: int = Field(default=14, ge=1, le=30)
    niche_youtube_base_url: str = "https://www.googleapis.com/youtube/v3"
    niche_exa_base_url: str = "https://api.exa.ai"
    niche_http_timeout_seconds: float = Field(default=30, gt=0)
    # Above the sum of the timeouts below: a slow run must end by itself, with its results.
    niche_run_timeout_seconds: float = Field(default=720, gt=0)
    niche_poll_seconds: int = Field(default=2, ge=1, le=30)
    niche_maintenance_seconds: int = Field(default=60, ge=1, le=3600)
    niche_max_videos: int = Field(default=15, ge=1, le=20)
    niche_youtube_candidates: int = Field(default=50, ge=1, le=50)
    # Each page is one of the project's 100 daily searches.
    niche_youtube_search_pages: int = Field(default=2, ge=1, le=5)
    niche_search_days: int = Field(default=365, ge=7, le=3650)
    # Below this, a view count says nothing about what works.
    niche_min_views: int = Field(default=1000, ge=0)
    # One prolific channel is not a niche.
    niche_videos_per_channel: int = Field(default=3, ge=1, le=20)
    niche_short_max_duration_seconds: int = Field(default=180, ge=1, le=180)
    niche_ytdlp_timeout_seconds: float = Field(default=20, gt=0, le=120)
    # Reads the public pages of the videos, which the official API does not cover.
    niche_captions_enabled: bool = True
    niche_metadata_concurrency: int = Field(default=2, ge=1, le=4)
    # Refusals in a row by one platform before a run stops asking it.
    niche_throttle_limit: int = Field(default=2, ge=1)
    niche_ytdlp_socket_timeout_seconds: float = Field(default=10, gt=0, le=30)
    niche_ytdlp_max_output_bytes: int = Field(default=8_388_608, ge=1024, le=16_777_216)
    niche_subtitle_max_bytes: int = Field(default=262_144, ge=1024, le=1_048_576)
    niche_transcript_chars: int = Field(default=3000, ge=400, le=8000)
    niche_hook_seconds: float = Field(default=3, gt=0, le=3)
    niche_third_party_discovery_enabled: bool = False
    niche_third_party_request_cost_usd: Decimal | None = Field(default=None, gt=0)
    niche_web_results: int = Field(default=5, ge=1, le=10)
    niche_excerpt_chars: int = Field(default=500, ge=50, le=500)
    niche_max_items: int = Field(default=24, ge=1, le=100)
    niche_item_chars: int = Field(default=240, ge=40, le=400)
    niche_llm_timeout_seconds: float = Field(default=90, gt=0)
    # Includes the reasoning of the model, which some models do not allow to turn off.
    niche_llm_max_tokens: int = Field(default=8000, ge=256, le=16000)
    niche_llm_overhead_tokens: int = Field(default=2048, ge=1024)
    # Current quota buckets: search has its own daily limit. Legacy projects can
    # retain 100 through configuration; unsuccessful requests count as well.
    niche_youtube_search_units: int = Field(default=1, ge=1)
    niche_youtube_video_units: int = Field(default=1, ge=1)
    niche_youtube_max_units: int = Field(default=1000, ge=1)
    niche_exa_search_cost_usd: Decimal = Field(default=Decimal("0.007"), ge=0)
    niche_exa_page_cost_usd: Decimal = Field(default=Decimal("0.001"), ge=0)
    niche_cost_safety_factor: Decimal = Field(default=Decimal("1.10"), ge=1)


class NicheSettings(Settings, NicheOptions):
    """Existing connection/model settings plus isolated research options."""


@lru_cache(maxsize=1)
def get_niche_settings() -> NicheSettings:
    return NicheSettings()
