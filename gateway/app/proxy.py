import asyncio
import json
import time
from collections.abc import AsyncIterable, Awaitable, Callable

import httpx
from fastapi import HTTPException, Request
from prometheus_client import Gauge, Histogram
from starlette.responses import Response, StreamingResponse

from .circuit_breaker import CircuitBreaker

TTFT = Histogram(
    "gateway_time_to_first_token_seconds", "Time until the first non-empty SSE token"
)
LATENCY = Histogram(
    "gateway_request_duration_seconds",
    "Time to receive the upstream response headers",
)
ACTIVE_STREAMS = Gauge(
    "gateway_active_streams", "Number of open upstream SSE streams"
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


class _ClosingStreamingResponse(StreamingResponse):
    def __init__(
        self,
        content: AsyncIterable[bytes],
        *,
        cleanup: Callable[[], Awaitable[None]],
        status_code: int,
        headers: dict[str, str],
        media_type: str | None,
    ) -> None:
        super().__init__(
            content,
            status_code=status_code,
            headers=headers,
            media_type=media_type,
        )
        self._cleanup = cleanup

    async def __call__(self, scope, receive, send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            await self._cleanup()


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
    on_stream_close: Callable[[], Awaitable[None]] | None = None,
) -> Response:
    if not await breaker.allow_request():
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
    request_id = getattr(request.state, "request_id", None)
    if request_id:
        upstream_request.headers["X-Request-ID"] = request_id
    request_started = getattr(request.state, "request_started_at", time.perf_counter())
    started = time.perf_counter()
    try:
        upstream = await client.send(upstream_request, stream=True)
    except asyncio.CancelledError:
        request.state.upstream_elapsed_ms = (time.perf_counter() - started) * 1000
        await breaker.release_probe()
        raise
    except httpx.TimeoutException as exc:
        request.state.upstream_elapsed_ms = (time.perf_counter() - started) * 1000
        await breaker.record_failure()
        raise HTTPException(
            status_code=503, detail="model server upstream timed out"
        ) from exc
    except httpx.HTTPError as exc:
        request.state.upstream_elapsed_ms = (time.perf_counter() - started) * 1000
        await breaker.record_failure()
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

    if is_stream:
        stream_completed = False
        stream_closed = False
        ACTIVE_STREAMS.inc()

        async def close_stream() -> None:
            nonlocal stream_closed
            if stream_closed:
                return
            stream_closed = True
            try:
                if not stream_completed:
                    await breaker.release_probe()
                request.state.upstream_elapsed_ms = (
                    time.perf_counter() - started
                ) * 1000
                await upstream.aclose()
            finally:
                try:
                    ACTIVE_STREAMS.dec()
                finally:
                    if on_stream_close is not None:
                        await on_stream_close()

        async def chunks():
            nonlocal stream_completed
            pending = bytearray()
            measured_ttft = False
            try:
                async for chunk in upstream.aiter_bytes():
                    request.state.streamed_chunks = (
                        getattr(request.state, "streamed_chunks", 0) + 1
                    )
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
                                ttft_seconds = time.perf_counter() - request_started
                                request.state.ttft_ms = ttft_seconds * 1000
                                TTFT.observe(ttft_seconds)
                                measured_ttft = True
                    yield chunk
                stream_completed = True
            except httpx.HTTPError:
                await breaker.record_failure()
                raise
            finally:
                await close_stream()
            if upstream.status_code < 500:
                await breaker.record_success()

        return _ClosingStreamingResponse(
            chunks(),
            cleanup=close_stream,
            status_code=upstream.status_code,
            headers=headers,
            media_type=None,
        )

    completed = False
    try:
        content = await upstream.aread()
        completed = True
    except httpx.TimeoutException as exc:
        await breaker.record_failure()
        raise HTTPException(
            status_code=503, detail="model server upstream timed out"
        ) from exc
    except httpx.HTTPError as exc:
        await breaker.record_failure()
        raise HTTPException(
            status_code=502, detail="model server request failed"
        ) from exc
    finally:
        if not completed:
            await breaker.release_probe()
        request.state.upstream_elapsed_ms = (time.perf_counter() - started) * 1000
        await upstream.aclose()
    if upstream.status_code < 500:
        await breaker.record_success()
    return Response(
        content=content,
        status_code=upstream.status_code,
        headers=headers,
        media_type=None,
    )

