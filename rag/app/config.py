from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="RAG_", extra="ignore")

    database_url: str = "postgresql://rag:rag-local-dev-only@postgres:5432/rag"
    llm_base_url: str = "http://gateway:8080/v1"
    llm_model: str = "Qwen/Qwen2.5-3B-Instruct-AWQ"
    llm_api_key: str | None = None
    embedding_model: str = "intfloat/multilingual-e5-small"
    embedding_dimensions: int = Field(default=384, gt=0, le=2000)
    request_timeout_seconds: float = 30.0
    database_timeout_seconds: float = 5.0
    chunk_size: int = 1000
    chunk_overlap: int = 150
