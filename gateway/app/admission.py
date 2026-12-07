import asyncio


class AdmissionController:
    def __init__(self, limit: int) -> None:
        if limit < 1:
            raise ValueError("limit must be positive")
        self.limit = limit
        self.in_flight = 0
        self._lock = asyncio.Lock()

    async def try_acquire(self) -> bool:
        async with self._lock:
            if self.in_flight >= self.limit:
                return False
            self.in_flight += 1
            return True

    async def release(self) -> None:
        async with self._lock:
            if self.in_flight < 1:
                raise RuntimeError("admission slot released without being acquired")
            self.in_flight -= 1
