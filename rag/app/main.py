from contextlib import asynccontextmanager
from typing import Any
from uuid import UUID, uuid4

import asyncpg  # type: ignore[import-untyped]
import httpx
from fastapi import FastAPI, HTTPException, Request, status
from pydantic import BaseModel, Field, field_validator

from .config import Settings
from .embeddings import Embedder
from .service import UpstreamFailure, UpstreamTimeout, complete_with_tools
from .store import DocumentStore, split_text


class DocumentInput(BaseModel):
    document_id: UUID = Field(default_factory=uuid4)
    title: str = Field(min_length=1, max_length=300)
    content: str = Field(min_length=1, max_length=100_000)

    @field_validator("title", "content")
    @classmethod
    def require_non_whitespace(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must contain non-whitespace characters")
        return value


class SearchInput(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    limit: int = Field(default=5, ge=1, le=10)

    @field_validator("query")
    @classmethod
    def require_non_whitespace(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must contain non-whitespace characters")
        return value


class ChatInput(BaseModel):
    question: str = Field(min_length=1, max_length=8000)
    limit: int = Field(default=5, ge=1, le=10)

    @field_validator("question")
    @classmethod
    def require_non_whitespace(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must contain non-whitespace characters")
        return value


def create_app(settings: Settings | None = None) -> FastAPI:
    config = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        store = None
        client = httpx.AsyncClient(
            timeout=httpx.Timeout(
                config.request_timeout_seconds,
                connect=min(config.request_timeout_seconds, 5),
            )
        )
        try:
            store = await DocumentStore.connect(
                config.database_url,
                config.database_timeout_seconds,
                config.embedding_dimensions,
            )
            app.state.store = store
            app.state.embedder = Embedder(config.embedding_model)
            app.state.http_client = client
            yield
        finally:
            await client.aclose()
            if store is not None:
                await store.close()

    app = FastAPI(title="OmniServe Hybrid RAG", lifespan=lifespan)
    app.state.settings = config

    @app.get("/health")
    async def health(request: Request) -> dict[str, str]:
        try:
            await request.app.state.store.health()
        except (asyncpg.PostgresError, asyncpg.InterfaceError, OSError, TimeoutError) as exc:
            raise HTTPException(status_code=503, detail="RAG database is unavailable") from exc
        return {"status": "ok"}

    @app.post("/api/documents", status_code=status.HTTP_201_CREATED)
    async def ingest_document(payload: DocumentInput, request: Request) -> dict[str, Any]:
        chunks = split_text(payload.content, config.chunk_size, config.chunk_overlap)
        embeddings = await _embed(request, chunks, passage=True)
        try:
            count = await request.app.state.store.ingest(
                payload.document_id, payload.title, chunks, embeddings
            )
        except (asyncpg.PostgresError, asyncpg.InterfaceError, OSError, TimeoutError) as exc:
            raise HTTPException(status_code=503, detail="RAG database is unavailable") from exc
        return {"document_id": str(payload.document_id), "chunks_indexed": count}

    @app.post("/api/search")
    async def search_documents(payload: SearchInput, request: Request) -> dict[str, Any]:
        results = await _search(request, payload.query, payload.limit)
        return {"results": results}

    @app.post("/api/chat")
    async def chat(payload: ChatInput, request: Request) -> dict[str, Any]:
        sources = await _search(request, payload.question, payload.limit)

        async def search_tool(query: str) -> list[dict[str, Any]]:
            return await _search(request, query, payload.limit)

        try:
            answer, citations = await complete_with_tools(
                request.app.state.http_client,
                config,
                payload.question,
                sources,
                search_tool,
            )
        except UpstreamTimeout as exc:
            raise HTTPException(status_code=504, detail="Model request timed out") from exc
        except UpstreamFailure as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        return {"answer": answer, "citations": citations}

    return app


async def _embed(request: Request, texts: list[str], passage: bool) -> list[list[float]]:
    prefix = "passage: " if passage else "query: "
    try:
        vectors = await request.app.state.embedder.embed(
            [prefix + text for text in texts]
        )
    except (OSError, RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=503, detail="Embedding model is unavailable") from exc
    dimensions = request.app.state.settings.embedding_dimensions
    if any(len(vector) != dimensions for vector in vectors):
        raise HTTPException(
            status_code=503,
            detail="Embedding model output does not match configured dimensions",
        )
    return vectors


async def _search(
    request: Request, query: str, limit: int
) -> list[dict[str, Any]]:
    embedding = (await _embed(request, [query], passage=False))[0]
    try:
        return await request.app.state.store.search(query, embedding, limit)
    except (asyncpg.PostgresError, asyncpg.InterfaceError, OSError, TimeoutError) as exc:
        raise HTTPException(status_code=503, detail="RAG database is unavailable") from exc


app = create_app()
