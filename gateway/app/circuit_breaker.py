import asyncio
import time


class CircuitBreaker:
    def __init__(self, failure_threshold: int = 5, recovery_seconds: float = 15) -> None:
        if failure_threshold < 1:
            raise ValueError("failure_threshold must be positive")
        self.failure_threshold = failure_threshold
        self.recovery_seconds = recovery_seconds
        self.failures = 0
        self.opened_at: float | None = None
        self.probe_in_flight = False
        self._lock = asyncio.Lock()

    async def allow_request(self) -> bool:
        async with self._lock:
            if self.opened_at is None:
                return True
            if time.monotonic() - self.opened_at < self.recovery_seconds:
                return False
            if self.probe_in_flight:
                return False
            self.probe_in_flight = True
            return True

    async def record_success(self) -> None:
        async with self._lock:
            self.failures = 0
            self.opened_at = None
            self.probe_in_flight = False

    async def record_failure(self) -> None:
        async with self._lock:
            self.failures += 1
            self.probe_in_flight = False
            if self.failures >= self.failure_threshold:
                self.opened_at = time.monotonic()

    async def release_probe(self) -> None:
        async with self._lock:
            self.probe_in_flight = False

