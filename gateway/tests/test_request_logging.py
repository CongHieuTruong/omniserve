import asyncio
import json
import logging
import uuid

import httpx
from app.request_logging import RequestLoggingMiddleware


def test_middleware_adds_uuid_and_emits_structured_request_log(caplog) -> None:
    async def scenario() -> None:
        async def endpoint(scope, receive, send) -> None:
            await send(
                {
                    "type": "http.response.start",
                    "status": 201,
                    "headers": [(b"content-type", b"text/plain")],
                }
            )
            await send(
                {
                    "type": "http.response.body",
                    "body": b"created",
                    "more_body": False,
                }
            )

        app = RequestLoggingMiddleware(endpoint)
        caplog.set_level(logging.INFO, logger="omniserve.gateway")
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.get("/")

        request_id = response.headers["x-request-id"]
        assert str(uuid.UUID(request_id)) == request_id
        log_entry = json.loads(caplog.records[-1].message)
        assert log_entry["request_id"] == request_id
        assert log_entry["status_code"] == 201
        assert log_entry["gateway_overhead_ms"] >= 0
        assert log_entry["ttft_ms"] is None
        assert log_entry["streamed_chunks"] == 0
        assert log_entry["total_latency_ms"] >= 0

    asyncio.run(scenario())


def test_middleware_preserves_valid_request_id() -> None:
    async def scenario() -> None:
        async def endpoint(scope, receive, send) -> None:
            await send({"type": "http.response.start", "status": 204, "headers": []})
            await send({"type": "http.response.body", "body": b""})

        request_id = str(uuid.uuid4())
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(
                app=RequestLoggingMiddleware(endpoint)
            ),
            base_url="http://test",
        ) as client:
            response = await client.get("/", headers={"X-Request-ID": request_id})

        assert response.headers["x-request-id"] == request_id

    asyncio.run(scenario())
