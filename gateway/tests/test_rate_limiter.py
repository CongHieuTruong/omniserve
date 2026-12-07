import asyncio

from app.rate_limiter import (
    RateLimitDecision,
    SlidingWindowRateLimiter,
    estimate_request_tokens,
)


class FakeRedis:
    def __init__(self, result):
        self.result = result
        self.args = None

    async def eval(self, *args):
        self.args = args
        return self.result


def test_sliding_window_calls_atomic_redis_script() -> None:
    async def scenario() -> None:
        redis = FakeRedis([1, 0])
        limiter = SlidingWindowRateLimiter(
            redis, request_limit=2, token_limit=100, window_seconds=10
        )

        decision = await limiter.allow("client-1", estimated_tokens=12)
        assert decision == RateLimitDecision(allowed=True)
        assert redis.args[1] == 2
        assert redis.args[2].startswith("rate-limit:requests:")
        assert "client-1" not in redis.args[2]
        assert redis.args[9] == 12

    asyncio.run(scenario())


def test_rate_limit_decision_exposes_retry_after() -> None:
    async def scenario() -> None:
        limiter = SlidingWindowRateLimiter(
            FakeRedis([0, 1501]), request_limit=2, token_limit=100, window_seconds=10
        )

        decision = await limiter.allow("client-1")
        assert not decision
        assert decision.retry_after == 2

    asyncio.run(scenario())


def test_token_estimate_counts_text_images_and_requested_completion() -> None:
    request = (
        b'{"messages":[{"role":"user","content":['
        b'{"type":"text","text":"12345678"},'
        b'{"type":"image_url","image_url":{"url":"data:image/png;base64,very-large"}}'
        b']}],"max_tokens":20}'
    )

    assert estimate_request_tokens(request) == 2 + 256 + 20


def test_token_estimate_assumes_default_completion_when_unset() -> None:
    assert estimate_request_tokens(b'{"prompt":"hello"}') == 2 + 256
    assert estimate_request_tokens(b'{"model":"model-id"}') == 1

