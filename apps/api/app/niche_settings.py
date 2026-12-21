"""Independent research configuration, keeping shared API settings untouched."""

from decimal import Decimal
from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class NicheSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    youtube_api_key: str = ""
    exa_api_key: str = ""
    openrouter_api_key: str = ""
    niche_max_cost_usd: Decimal = Field(default=Decimal("0.50"), gt=0, le=10)
    niche_cache_days: int = Field(default=14, ge=1, le=30)
    niche_rate_limit: str = "5/hour"


@lru_cache(maxsize=1)
def get_niche_settings() -> NicheSettings:
    return NicheSettings()
