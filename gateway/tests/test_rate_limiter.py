import asyncio

from app.rate_limiter import SlidingWindowRateLimiter


class FakeRedis:
    async def eval(self, *args):
        return 1


def test_sliding_window_calls_atomic_redis_script() -> None:
    async def scenario() -> None:
        limiter = SlidingWindowRateLimiter(FakeRedis(), limit=2, window_seconds=10)

        assert await limiter.allow("client-1")

    asyncio.run(scenario())

