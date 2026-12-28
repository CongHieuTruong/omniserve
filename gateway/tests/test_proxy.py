import asyncio
import json

import httpx
from app.circuit_breaker import CircuitBreaker
from app.proxy import ACTIVE_STREAMS, TTFT, proxy_request
from fastapi import FastAPI, Request


def test_proxy_streams_sse_and_preserves_response_status() -> None:
    async def scenario() -> None:
        async def upstream_handler(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                content=b'data: {"choices":[{"delta":{"content":"token"}}]}\n\n',
            )

        transport = httpx.MockTransport(upstream_handler)
        client = httpx.AsyncClient(transport=transport)
        app = FastAPI()
        before_ttft = next(
            sample.value
            for metric in TTFT.collect()
            for sample in metric.samples
            if sample.name == "gateway_time_to_first_token_seconds_count"
        )
        before_active_streams = next(
            sample.value
            for metric in ACTIVE_STREAMS.collect()
            for sample in metric.samples
            if sample.name == "gateway_active_streams"
        )

        @app.get("/proxy")
        async def endpoint(request: Request):
            return await proxy_request(
                request, "v1/chat/completions", client, "http://model", CircuitBreaker()
            )

        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://test",
            ) as test_client:
                response = await test_client.get("/proxy")
            assert response.status_code == 200
            assert response.headers["content-type"].startswith("text/event-stream")
            assert response.content == b'data: {"choices":[{"delta":{"content":"token"}}]}\n\n'
            after_active_streams = next(
                sample.value
                for metric in ACTIVE_STREAMS.collect()
                for sample in metric.samples
                if sample.name == "gateway_active_streams"
            )
            assert after_active_streams == before_active_streams
            after_ttft = next(
                sample.value
                for metric in TTFT.collect()
                for sample in metric.samples
                if sample.name == "gateway_time_to_first_token_seconds_count"
            )
            assert after_ttft == before_ttft + 1
        finally:
            await client.aclose()

    asyncio.run(scenario())


def test_proxy_closes_upstream_stream_when_client_disconnects() -> None:
    async def scenario() -> None:
        upstream_closed = asyncio.Event()
        stream_closed_callback = asyncio.Event()
        response_started = asyncio.Event()

        class HangingStream(httpx.AsyncByteStream):
            async def __aiter__(self):
                yield b"data: {\"choices\":[{\"delta\":{\"content\":\"token\"}}]}\n\n"
                await asyncio.Event().wait()

            async def aclose(self) -> None:
                upstream_closed.set()

        async def upstream_handler(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                stream=HangingStream(),
            )

        client = httpx.AsyncClient(transport=httpx.MockTransport(upstream_handler))
        app = FastAPI()

        @app.get("/proxy")
        async def endpoint(request: Request):
            async def on_stream_close() -> None:
                stream_closed_callback.set()

            return await proxy_request(
                request,
                "v1/chat/completions",
                client,
                "http://model",
                CircuitBreaker(),
                on_stream_close=on_stream_close,
            )

        request_sent = False

        async def receive():
            nonlocal request_sent
            if not request_sent:
                request_sent = True
                return {"type": "http.request", "body": b"", "more_body": False}
            await response_started.wait()
            return {"type": "http.disconnect"}

        async def send(message):
            if message["type"] == "http.response.start":
                response_started.set()

        scope = {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": "1.1",
            "method": "GET",
            "scheme": "http",
            "path": "/proxy",
            "raw_path": b"/proxy",
            "query_string": b"",
            "root_path": "",
            "headers": [],
            "client": ("127.0.0.1", 1234),
            "server": ("test", 80),
        }

        try:
            await asyncio.wait_for(app(scope, receive, send), timeout=2)
            assert upstream_closed.is_set()
            assert stream_closed_callback.is_set()
        finally:
            await client.aclose()

    asyncio.run(scenario())


def test_proxy_returns_503_and_records_timeout_failure() -> None:
    async def scenario() -> None:
        async def upstream_handler(_request: httpx.Request) -> httpx.Response:
            raise httpx.ReadTimeout("upstream timed out")

        client = httpx.AsyncClient(transport=httpx.MockTransport(upstream_handler))
        breaker = CircuitBreaker(failure_threshold=1)
        app = FastAPI()

        @app.get("/proxy")
        async def endpoint(request: Request):
            return await proxy_request(
                request, "v1/models", client, "http://model", breaker
            )

        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as test_client:
                response = await test_client.get("/proxy")

            assert response.status_code == 503
            assert "timed out" in response.json()["detail"]
            assert breaker.failures == 1
        finally:
            await client.aclose()

    asyncio.run(scenario())


def test_proxy_maps_upstream_body_read_error_to_502_and_closes_response() -> None:
    async def scenario() -> None:
        upstream_closed = asyncio.Event()

        class BrokenBodyStream(httpx.AsyncByteStream):
            async def __aiter__(self):
                yield b"partial response body"
                raise httpx.ReadError("upstream body read failed")

            async def aclose(self) -> None:
                upstream_closed.set()

        async def upstream_handler(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, stream=BrokenBodyStream())

        client = httpx.AsyncClient(transport=httpx.MockTransport(upstream_handler))
        breaker = CircuitBreaker(failure_threshold=1)
        app = FastAPI()

        @app.get("/proxy")
        async def endpoint(request: Request):
            return await proxy_request(
                request, "v1/models", client, "http://model", breaker
            )

        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
                base_url="http://test",
            ) as test_client:
                response = await test_client.get("/proxy")

            assert response.status_code == 502
            assert response.json() == {"detail": "model server request failed"}
            assert breaker.failures == 1
            assert upstream_closed.is_set()
        finally:
            await client.aclose()

    asyncio.run(scenario())


def test_proxy_preserves_vision_image_url_and_base64_payload() -> None:
    async def scenario() -> None:
        image_message = {
            "model": "Qwen/Qwen2.5-VL-3B-Instruct-AWQ",
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "Describe this image."},
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": "data:image/png;base64,ZmFrZQ=="
                            },
                        },
                    ],
                }
            ],
        }
        received = {}

        async def upstream_handler(request: httpx.Request) -> httpx.Response:
            received.update(json.loads(await request.aread()))
            return httpx.Response(200, json={"choices": []})

        client = httpx.AsyncClient(
            transport=httpx.MockTransport(upstream_handler)
        )
        app = FastAPI()

        @app.post("/proxy")
        async def endpoint(request: Request):
            return await proxy_request(
                request, "v1/chat/completions", client, "http://model", CircuitBreaker()
            )

        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://test",
            ) as test_client:
                response = await test_client.post("/proxy", json=image_message)
            assert response.status_code == 200
            assert received == image_message
        finally:
            await client.aclose()

    asyncio.run(scenario())

