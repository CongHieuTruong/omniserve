from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, HTTPException, Request
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from redis.asyncio import Redis
from redis.exceptions import RedisError
from starlette.responses import Response, StreamingResponse

from .admission import AdmissionController
from .circuit_breaker import CircuitBreaker
from .config import get_settings
from .proxy import proxy_request
from .rate_limiter import SlidingWindowRateLimiter, estimate_request_tokens
from .request_logging import RequestLoggingMiddleware

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.http_client = httpx.AsyncClient(
        timeout=httpx.Timeout(
            settings.upstream_timeout, connect=min(settings.upstream_timeout, 10)
        ),
        limits=httpx.Limits(
            max_connections=settings.http_max_connections,
            max_keepalive_connections=settings.http_max_keepalive_connections,
            keepalive_expiry=settings.http_keepalive_expiry,
        ),
    )
    app.state.redis = Redis.from_url(settings.redis_url, decode_responses=True)
    app.state.rate_limiter = SlidingWindowRateLimiter(
        app.state.redis,
        settings.rate_limit_requests,
        settings.rate_limit_tokens_per_minute,
        settings.rate_limit_window_seconds,
    )
    app.state.admission = AdmissionController(settings.max_in_flight_requests)
    app.state.circuit_breaker = CircuitBreaker(
        settings.circuit_failure_threshold, settings.circuit_recovery_seconds
    )
    try:
        yield
    finally:
        await app.state.http_client.aclose()
        await app.state.redis.aclose()


app = FastAPI(title="OmniServe Gateway", lifespan=lifespan)
app.add_middleware(RequestLoggingMiddleware)


@app.get("/health")
async def health(request: Request) -> dict[str, str]:
    try:
        await request.app.state.redis.ping()
    except RedisError as exc:
        raise HTTPException(status_code=503, detail="Redis is unavailable") from exc
    try:
        upstream = await request.app.state.http_client.get(
            f"{settings.upstream_url.rstrip('/')}/health", timeout=2
        )
        upstream.raise_for_status()
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=503, detail="model server is unavailable") from exc
    return {"status": "ok"}


@app.get("/metrics")
async def metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.api_route("/v1/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
async def model_proxy(request: Request, path: str) -> Response:
    identity = request.headers.get("x-api-key")
    if not identity:
        identity = request.client.host if request.client else "unknown"
    body = await request.body()
    try:
        decision = await request.app.state.rate_limiter.allow(
            identity, estimate_request_tokens(body)
        )
    except RedisError as exc:
        raise HTTPException(status_code=503, detail="rate limiter is unavailable") from exc
    if not decision:
        raise HTTPException(
            status_code=429,
            detail="rate limit exceeded",
            headers={"Retry-After": str(max(1, decision.retry_after))},
        )
    if not await request.app.state.admission.try_acquire():
        raise HTTPException(
            status_code=503,
            detail="gateway is at its in-flight request limit",
            headers={"Retry-After": "1"},
        )

    released = False

    async def release_admission() -> None:
        nonlocal released
        if not released:
            await request.app.state.admission.release()
            released = True

    try:
        response = await proxy_request(
            request,
            f"v1/{path}",
            request.app.state.http_client,
            settings.upstream_url,
            request.app.state.circuit_breaker,
            on_stream_close=release_admission,
        )
    except BaseException:
        await release_admission()
        raise
    if not isinstance(response, StreamingResponse):
        await release_admission()
    return response

