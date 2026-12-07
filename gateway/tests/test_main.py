import asyncio

import httpx
from app import main
from app.admission import AdmissionController
from app.circuit_breaker import CircuitBreaker
from app.rate_limiter import RateLimitDecision


class FakeRateLimiter:
    def __init__(self, decision):
        self.decision = decision
        self.identity = None
        self.estimated_tokens = None

    async def allow(self, identity, estimated_tokens):
        self.identity = identity
        self.estimated_tokens = estimated_tokens
        return self.decision


def test_rate_limit_uses_api_key_and_returns_retry_after() -> None:
    async def scenario() -> None:
        limiter = FakeRateLimiter(RateLimitDecision(False, retry_after=9))
        main.app.state.rate_limiter = limiter
        main.app.state.admission = AdmissionController(limit=1)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main.app), base_url="http://test"
        ) as client:
            response = await client.post(
                "/v1/chat/completions",
                headers={"X-API-Key": "secret-client-key"},
                json={"messages": [{"role": "user", "content": "hello"}]},
            )

        assert response.status_code == 429
        assert response.headers["retry-after"] == "9"
        assert limiter.identity == "secret-client-key"
        assert limiter.estimated_tokens > 0

    asyncio.run(scenario())


def test_admission_limit_fails_fast_with_service_unavailable() -> None:
    async def scenario() -> None:
        limiter = FakeRateLimiter(RateLimitDecision(True))
        admission = AdmissionController(limit=1)
        assert await admission.try_acquire()
        main.app.state.rate_limiter = limiter
        main.app.state.admission = admission
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main.app), base_url="http://test"
        ) as client:
            response = await client.post("/v1/chat/completions", json={})

        assert response.status_code == 503
        assert response.headers["retry-after"] == "1"
        await admission.release()

    asyncio.run(scenario())


def test_request_id_is_forwarded_to_upstream(monkeypatch) -> None:
    async def scenario() -> None:
        received_request_id = None

        async def upstream_handler(request: httpx.Request) -> httpx.Response:
            nonlocal received_request_id
            received_request_id = request.headers["x-request-id"]
            return httpx.Response(200, json={"data": []})

        upstream_client = httpx.AsyncClient(
            transport=httpx.MockTransport(upstream_handler)
        )
        main.app.state.rate_limiter = FakeRateLimiter(RateLimitDecision(True))
        main.app.state.admission = AdmissionController(limit=1)
        main.app.state.http_client = upstream_client
        main.app.state.circuit_breaker = CircuitBreaker()
        monkeypatch.setattr(main.settings, "upstream_url", "http://model")

        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=main.app), base_url="http://test"
            ) as client:
                response = await client.get(
                    "/v1/models", headers={"X-Request-ID": "not-a-uuid"}
                )

            assert response.status_code == 200
            assert received_request_id == response.headers["x-request-id"]
        finally:
            await upstream_client.aclose()

    asyncio.run(scenario())
