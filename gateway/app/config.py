from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    upstream_url: str = "http://vllm:8000"
    redis_url: str = "redis://redis:6379/0"
    rate_limit_requests: int = 60
    rate_limit_window_seconds: int = 60
    circuit_failure_threshold: int = 5
    circuit_recovery_seconds: float = 15
    request_timeout_seconds: float = 300


@lru_cache
def get_settings() -> Settings:
    return Settings()

