import asyncio
import json

import httpx
from app.circuit_breaker import CircuitBreaker
from app.proxy import TTFT, proxy_request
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

