"""Research settings extend the worker settings without changing its pipeline."""

from decimal import Decimal
from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from ..settings import Settings


class NicheOptions(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    youtube_api_key: str = ""
    exa_api_key: str = ""
    niche_max_cost_usd: Decimal = Field(default=Decimal("0.50"), gt=0, le=10)
    niche_cache_days: int = Field(default=14, ge=1, le=30)
    niche_youtube_base_url: str = "https://www.googleapis.com/youtube/v3"
    niche_exa_base_url: str = "https://api.exa.ai"
    niche_http_timeout_seconds: float = Field(default=30, gt=0)
    niche_run_timeout_seconds: float = Field(default=240, gt=0)
    niche_poll_seconds: int = Field(default=2, ge=1, le=30)
    niche_maintenance_seconds: int = Field(default=60, ge=1, le=3600)
    niche_max_videos: int = Field(default=15, ge=1, le=50)
    niche_web_results: int = Field(default=5, ge=1, le=10)
    niche_excerpt_chars: int = Field(default=500, ge=50, le=500)
    niche_max_items: int = Field(default=60, ge=1, le=100)
    niche_item_chars: int = Field(default=240, ge=40, le=400)
    niche_llm_max_tokens: int = Field(default=4096, ge=256, le=16000)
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
