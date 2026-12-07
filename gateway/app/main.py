from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, HTTPException, Request
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from redis.asyncio import Redis
from redis.exceptions import RedisError
from starlette.responses import Response

from .circuit_breaker import CircuitBreaker
from .config import get_settings
from .proxy import proxy_request
from .rate_limiter import SlidingWindowRateLimiter

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.http_client = httpx.AsyncClient(
        timeout=httpx.Timeout(settings.request_timeout_seconds, connect=10)
    )
    app.state.redis = Redis.from_url(settings.redis_url, decode_responses=True)
    app.state.rate_limiter = SlidingWindowRateLimiter(
        app.state.redis,
        settings.rate_limit_requests,
        settings.rate_limit_window_seconds,
    )
    app.state.circuit_breaker = CircuitBreaker(
        settings.circuit_failure_threshold, settings.circuit_recovery_seconds
    )
    try:
        yield
    finally:
        await app.state.http_client.aclose()
        await app.state.redis.aclose()


app = FastAPI(title="OmniServe Gateway", lifespan=lifespan)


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
    identity = request.client.host if request.client else "unknown"
    try:
        allowed = await request.app.state.rate_limiter.allow(identity)
    except RedisError as exc:
        raise HTTPException(status_code=503, detail="rate limiter is unavailable") from exc
    if not allowed:
        raise HTTPException(status_code=429, detail="rate limit exceeded")
    return await proxy_request(
        request,
        f"v1/{path}",
        request.app.state.http_client,
        settings.upstream_url,
        request.app.state.circuit_breaker,
    )

