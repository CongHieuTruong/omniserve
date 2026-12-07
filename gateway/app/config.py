from functools import lru_cache

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    upstream_url: str = "http://vllm:8000"
    redis_url: str = "redis://redis:6379/0"
    rate_limit_requests: int = 60
    rate_limit_window_seconds: int = 60
    rate_limit_tokens_per_minute: int = 30000
    circuit_failure_threshold: int = 5
    circuit_recovery_seconds: float = 15
    upstream_timeout: float = Field(
        default=300,
        gt=0,
        validation_alias=AliasChoices("UPSTREAM_TIMEOUT", "REQUEST_TIMEOUT_SECONDS"),
    )
    http_max_connections: int = Field(default=200, ge=1)
    http_max_keepalive_connections: int = Field(default=20, ge=0)
    http_keepalive_expiry: float = Field(default=5, gt=0)
    max_in_flight_requests: int = Field(default=100, ge=1)


@lru_cache
def get_settings() -> Settings:
    return Settings()

