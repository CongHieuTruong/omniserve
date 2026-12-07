import time
import uuid

from redis.asyncio import Redis

_SLIDING_WINDOW_SCRIPT = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local member = ARGV[4]
redis.call('ZREMRANGEBYSCORE', key, 0, now - window)
local count = redis.call('ZCARD', key)
if count >= limit then
  return 0
end
redis.call('ZADD', key, now, member)
redis.call('PEXPIRE', key, window)
return 1
"""


class SlidingWindowRateLimiter:
    def __init__(self, redis: Redis, limit: int, window_seconds: int) -> None:
        if limit < 1 or window_seconds < 1:
            raise ValueError("limit and window_seconds must be positive")
        self.redis = redis
        self.limit = limit
        self.window_ms = window_seconds * 1000

    async def allow(self, identity: str) -> bool:
        now_ms = int(time.time() * 1000)
        result = await self.redis.eval(
            _SLIDING_WINDOW_SCRIPT,
            1,
            f"rate-limit:{identity}",
            now_ms,
            self.window_ms,
            self.limit,
            f"{now_ms}:{uuid.uuid4()}",
        )
        return bool(result)

