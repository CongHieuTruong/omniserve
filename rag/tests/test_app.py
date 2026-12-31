import httpx
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from rag.app.config import Settings
from rag.app.main import create_app


class FakeEmbedder:
    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [[0.1] * 384 for _ in texts]


class FakeStore:
    async def search(self, query: str, embedding: list[float], limit: int):
        return [
            {
                "document_id": "doc-1",
                "title": "Source",
                "content": "Relevant source text",
                "score": 0.03,
            }
        ][:limit]

    async def ingest(self, document_id, title, chunks, embeddings):
        return len(chunks)


def _app(handler) -> FastAPI:
    app = create_app(Settings(request_timeout_seconds=0.1))
    app.state.store = FakeStore()
    app.state.embedder = FakeEmbedder()
    app.state.http_client = httpx.AsyncClient(
        transport=httpx.MockTransport(handler)
    )
    return app


@pytest.mark.asyncio
async def test_chat_maps_model_timeout_to_gateway_timeout():
    def timeout(_request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    app = _app(timeout)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post("/api/chat", json={"question": "What is this?"})
    await app.state.http_client.aclose()

    assert response.status_code == 504
    assert response.json() == {"detail": "Model request timed out"}


@pytest.mark.asyncio
async def test_chat_allows_only_declared_search_tool():
    def unexpected_tool(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "tool_calls": [
                                {
                                    "id": "call-1",
                                    "function": {
                                        "name": "delete_documents",
                                        "arguments": "{}",
                                    },
                                }
                            ]
                        }
                    }
                ]
            },
        )

    app = _app(unexpected_tool)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post("/api/chat", json={"question": "Remove things"})
    await app.state.http_client.aclose()

    assert response.status_code == 502
    assert response.json() == {"detail": "Model requested a tool that is not allowlisted"}


@pytest.mark.asyncio
async def test_chat_executes_allowlisted_search_then_returns_answer():
    calls = 0

    def tool_roundtrip(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "tool_calls": [
                                    {
                                        "id": "call-1",
                                        "function": {
                                            "name": "search_documents",
                                            "arguments": '{"query":"source details"}',
                                        },
                                    }
                                ]
                            }
                        }
                    ]
                },
            )
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "Grounded answer [Source]"}}]},
        )

    app = _app(tool_roundtrip)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post("/api/chat", json={"question": "Explain it"})
    await app.state.http_client.aclose()

    assert response.status_code == 200
    assert response.json()["answer"] == "Grounded answer [Source]"
    assert response.json()["citations"][0]["title"] == "Source"
    assert calls == 2


@pytest.mark.asyncio
async def test_document_ingestion_returns_indexed_chunk_count():
    def unused(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("document indexing must not call the model")

    app = _app(unused)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/api/documents",
            json={"title": "Guide", "content": "A short source document"},
        )
    await app.state.http_client.aclose()

    assert response.status_code == 201
    assert response.json()["chunks_indexed"] == 1


@pytest.mark.asyncio
async def test_search_rejects_out_of_range_limit():
    def unused(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("invalid input must be rejected before external I/O")

    app = _app(unused)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/api/search", json={"query": "question", "limit": 11}
        )
    await app.state.http_client.aclose()

    assert response.status_code == 422
