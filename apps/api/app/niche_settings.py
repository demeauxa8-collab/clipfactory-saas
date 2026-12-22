"""Independent research configuration, keeping shared API settings untouched.

The API holds no provider key: only the worker calls YouTube, Exa and OpenRouter.
"""

from decimal import Decimal
from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class NicheSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)
    # Off until the worker process and its keys are in place. Same flag on both sides.
    niche_research_enabled: bool = False
    niche_max_cost_usd: Decimal = Field(default=Decimal("0.20"), gt=0, le=10)
    niche_cache_days: int = Field(default=14, ge=1, le=30)
    # Anti-burst only: it lives in this process's memory and restarts from zero with it.
    niche_rate_limit: str = "5/hour"
    # Hard daily ceilings, held in the database. A run makes one or two YouTube searches and
    # the project is allowed 100 a day, shared with every other use of the same key.
    niche_daily_runs_per_account: int = Field(default=3, ge=0)
    niche_daily_runs: int = Field(default=50, ge=0)
    niche_daily_cost_usd: Decimal = Field(default=Decimal("1.00"), ge=0)


@lru_cache(maxsize=1)
def get_niche_settings() -> NicheSettings:
    return NicheSettings()
