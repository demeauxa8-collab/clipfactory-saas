from functools import lru_cache

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class AgencySettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="agency_", env_file=".env", extra="ignore")

    invite_days: int = Field(default=7, ge=1, le=30)
    review_max_days: int = Field(default=90, ge=1, le=90)
    review_days: int = Field(default=14, ge=1, le=90)
    preview_ttl_seconds: int = Field(default=300, ge=1, le=600)
    public_read_limit: str = "60/minute"
    public_write_limit: str = "30/minute"
    export_metadata_max_bytes: int = Field(default=8_000_000, ge=1024)
    export_max_clips: int = Field(default=1000, ge=1, le=10000)
    export_max_bytes: int = Field(default=2_000_000_000, ge=1024)
    export_retention_hours: int = Field(default=24, ge=1, le=24)
    # Per organization: exports waiting or running, and finished archives kept on disk.
    export_max_pending: int = Field(default=3, ge=1, le=20)
    export_max_kept: int = Field(default=5, ge=1, le=50)
    # The video pipeline writes to the same disk: leave it this much room.
    export_min_free_bytes: int = Field(default=20_000_000_000, ge=0)
    export_poll_seconds: float = Field(default=5, gt=0)
    export_lease_seconds: int = Field(default=120, ge=60)

    @model_validator(mode="after")
    def review_lifetime(self):
        if self.review_days > self.review_max_days:
            raise ValueError("Default review lifetime exceeds its maximum")
        return self


@lru_cache(maxsize=1)
def get_agency_settings() -> AgencySettings:
    return AgencySettings()
