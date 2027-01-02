from functools import lru_cache
from typing import Literal

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# As long as the signature it makes (RFC 7518): anybody can guess an empty one.
SHARED_SECRET_BYTES = 32


class Settings(BaseSettings):
    # A refusal at the start goes to a log: it names the setting, never what it holds.
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", hide_input_in_errors=True
    )

    # Postgres
    database_url: str
    database_pool_min: int = 1
    database_pool_max: int = 10

    # Supabase
    supabase_url: str
    supabase_jwt_secret: str

    # Redis
    redis_url: str = "redis://localhost:6379/0"

    # Stripe
    stripe_secret_key: str
    stripe_webhook_secret: str
    stripe_starter_price_id: str
    # Customer portal configuration created by ops/stripe/bootstrap.py (bpc_...).
    # Empty: Stripe's default portal configuration.
    stripe_portal_configuration_id: str = ""

    # R2
    storage_backend: Literal["r2", "local"] = "r2"
    storage_local_dir: str = ""
    media_signing_secret: str = ""
    r2_account_id: str = ""
    r2_access_key_id: str = ""
    r2_secret_access_key: str = ""
    r2_bucket_clips: str = "clipfactory-clips"
    r2_endpoint_url: str = ""

    # App
    web_base_url: str = "http://localhost:3000"
    api_base_url: str = "http://localhost:8000"
    media_base_url: str = ""
    turnstile_secret_key: str = ""
    env: Literal["dev", "prod"] = "dev"
    cors_allow_origins: str = "http://localhost:3000"
    cors_allow_origin_regex: str = ""
    log_level: str = "INFO"

    # Videos of free trials taken in 24 hours, for the whole product. 0: no trial.
    trial_videos_per_day: int = 25

    # Campaigns that one account may open, for good: nothing takes one away yet.
    campaigns_per_account: int = 500

    # Whose clips can have a word put right (services/corrections.py): nobody's when empty,
    # "everyone", or account ids separated by commas. The same value as the worker and the site.
    corrections_for: str = ""

    # Who may win clients from here (/prospects): nobody when empty, "everyone", or account ids
    # separated by commas. The site reads the same setting.
    prospects_for: str = ""

    # Analytics — first-party always on; PostHog mirror optional (empty key = off)
    posthog_api_key: str = ""
    posthog_host: str = "https://eu.posthog.com"

    @field_validator("supabase_jwt_secret")
    @classmethod
    def _validate_shared_secret(cls, secret: str) -> str:
        if secret and len(secret.encode("utf-8")) < SHARED_SECRET_BYTES:
            raise ValueError(
                f"SUPABASE_JWT_SECRET holds {len(secret)} characters and needs at least "
                f"{SHARED_SECRET_BYTES}: copy it whole from Supabase (Settings > JWT Keys), "
                "or leave it empty when the project signs with its own keys"
            )
        return secret

    @model_validator(mode="after")
    def _validate_storage(self) -> "Settings":
        if self.storage_backend == "local":
            if not self.storage_local_dir:
                raise ValueError("STORAGE_LOCAL_DIR is required for local storage")
            if len(self.media_signing_secret.encode("utf-8")) < 32:
                raise ValueError("MEDIA_SIGNING_SECRET must be at least 32 bytes")
        elif not all((self.r2_account_id, self.r2_access_key_id,
                      self.r2_secret_access_key, self.r2_endpoint_url)):
            raise ValueError("R2 credentials are required for R2 storage")
        return self

    @property
    def cors_origins_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_allow_origins.split(",") if origin.strip()]

    @property
    def is_dev(self) -> bool:
        return self.env == "dev"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
