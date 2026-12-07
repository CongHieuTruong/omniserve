import asyncio

from app.circuit_breaker import CircuitBreaker


def test_breaker_opens_and_allows_one_recovery_probe() -> None:
    async def scenario() -> None:
        breaker = CircuitBreaker(failure_threshold=1, recovery_seconds=0)
        await breaker.record_failure()

        assert await breaker.allow_request()
        assert not await breaker.allow_request()
        await breaker.record_success()
        assert await breaker.allow_request()

    asyncio.run(scenario())

