import json
import time

import httpx
from fastapi import HTTPException, Request
from prometheus_client import Counter, Histogram
from starlette.responses import Response, StreamingResponse

from .circuit_breaker import CircuitBreaker

REQUESTS = Counter(
    "gateway_requests_total", "Requests proxied to the model server", ("status",)
)
TTFT = Histogram(
    "gateway_time_to_first_token_seconds", "Time until the first non-empty SSE token"
)
LATENCY = Histogram(
    "gateway_request_duration_seconds",
    "Time to receive the upstream response headers",
)
_HOP_BY_HOP_HEADERS = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailer",
    "transfer-encoding",
    "upgrade",
}


def _event_has_content(frame: bytes) -> bool:
    data = b"\n".join(
        line[5:].lstrip()
        for line in frame.splitlines()
        if line.startswith(b"data:")
    )
    if not data or data == b"[DONE]":
        return False
    try:
        payload = json.loads(data)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return False
    if not isinstance(payload, dict):
        return False
    return any(
        isinstance(choice.get("delta"), dict)
        and bool(choice["delta"].get("content"))
        for choice in payload.get("choices", [])
        if isinstance(choice, dict)
    )


async def proxy_request(
    request: Request,
    path: str,
    client: httpx.AsyncClient,
    upstream_url: str,
    breaker: CircuitBreaker,
) -> Response:
    if not await breaker.allow_request():
        REQUESTS.labels(status="circuit_open").inc()
        raise HTTPException(status_code=503, detail="model server circuit is open")

    body = await request.body()
    upstream_request = client.build_request(
        request.method,
        f"{upstream_url.rstrip('/')}/{path}",
        params=request.query_params,
        content=body,
        headers={
            key: value
            for key, value in request.headers.items()
            if key.lower() not in _HOP_BY_HOP_HEADERS
            and key.lower() not in {"host", "content-length"}
        },
    )
    started = time.perf_counter()
    try:
        upstream = await client.send(upstream_request, stream=True)
    except httpx.HTTPError as exc:
        await breaker.record_failure()
        REQUESTS.labels(status="502").inc()
        raise HTTPException(status_code=502, detail="model server request failed") from exc

    LATENCY.observe(time.perf_counter() - started)
    if upstream.status_code >= 500:
        await breaker.record_failure()

    headers = {
        key: value
        for key, value in upstream.headers.items()
        if key.lower() not in _HOP_BY_HOP_HEADERS
        and key.lower() not in {"content-length", "content-encoding"}
    }
    is_stream = "text/event-stream" in headers.get("content-type", "").lower()
    if not is_stream and body:
        try:
            is_stream = bool(json.loads(body).get("stream", False))
        except (json.JSONDecodeError, UnicodeDecodeError, AttributeError):
            is_stream = False
    if is_stream:
        headers.setdefault("cache-control", "no-cache")
        headers.setdefault("x-accel-buffering", "no")

    REQUESTS.labels(status=str(upstream.status_code)).inc()
    if is_stream:
        async def chunks():
            pending = bytearray()
            measured_ttft = False
            completed = False
            try:
                async for chunk in upstream.aiter_bytes():
                    if not measured_ttft:
                        pending.extend(chunk)
                        while b"\n\n" in pending or b"\r\n\r\n" in pending:
                            separators = [
                                (pending.find(b"\n\n"), 2),
                                (pending.find(b"\r\n\r\n"), 4),
                            ]
                            separators = [item for item in separators if item[0] >= 0]
                            position, width = min(separators)
                            frame = bytes(pending[:position])
                            del pending[: position + width]
                            if _event_has_content(frame):
                                TTFT.observe(time.perf_counter() - started)
                                measured_ttft = True
                    yield chunk
                completed = True
            except httpx.HTTPError:
                await breaker.record_failure()
                raise
            finally:
                if not completed:
                    await breaker.release_probe()
                await upstream.aclose()
            if upstream.status_code < 500:
                await breaker.record_success()

        return StreamingResponse(
            chunks(),
            status_code=upstream.status_code,
            headers=headers,
            media_type=None,
        )

    completed = False
    try:
        content = await upstream.aread()
        completed = True
    except httpx.HTTPError:
        await breaker.record_failure()
        raise
    finally:
        if not completed:
            await breaker.release_probe()
        await upstream.aclose()
    if upstream.status_code < 500:
        await breaker.record_success()
    return Response(
        content=content,
        status_code=upstream.status_code,
        headers=headers,
        media_type=None,
    )

