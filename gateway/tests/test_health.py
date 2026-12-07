import asyncio
from types import SimpleNamespace

import httpx
import pytest
from app.main import health
from fastapi import HTTPException


class HealthyRedis:
    async def ping(self) -> bool:
        return True


def build_request(client: httpx.AsyncClient) -> SimpleNamespace:
    state = SimpleNamespace(redis=HealthyRedis(), http_client=client)
    return SimpleNamespace(app=SimpleNamespace(state=state))


def test_health_requires_healthy_model_server() -> None:
    async def scenario() -> None:
        async def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(503)

        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        try:
            with pytest.raises(HTTPException) as error:
                await health(build_request(client))
            assert error.value.status_code == 503
        finally:
            await client.aclose()

    asyncio.run(scenario())


def test_health_returns_ok_when_dependencies_are_healthy() -> None:
    async def scenario() -> None:
        async def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200)

        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        try:
            assert await health(build_request(client)) == {"status": "ok"}
        finally:
            await client.aclose()

    asyncio.run(scenario())

