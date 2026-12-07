import hashlib
import json
import math
import time
import uuid
from dataclasses import dataclass

from redis.asyncio import Redis

_SLIDING_WINDOW_SCRIPT = """
local request_key = KEYS[1]
local token_key = KEYS[2]
local now = tonumber(ARGV[1])
local request_window = tonumber(ARGV[2])
local token_window = tonumber(ARGV[3])
local request_limit = tonumber(ARGV[4])
local token_limit = tonumber(ARGV[5])
local token_cost = tonumber(ARGV[6])
local request_member = ARGV[7]
local token_member = ARGV[8]

redis.call('ZREMRANGEBYSCORE', request_key, 0, now - request_window)
redis.call('ZREMRANGEBYSCORE', token_key, 0, now - token_window)

local request_count = redis.call('ZCARD', request_key)
local token_events = redis.call('ZRANGE', token_key, 0, -1, 'WITHSCORES')
local token_total = 0
for i = 1, #token_events, 2 do
  token_total = token_total + tonumber(string.match(token_events[i], ':(%d+)$'))
end

local retry_ms = 0
if request_count >= request_limit then
  local oldest = redis.call('ZRANGE', request_key, 0, 0, 'WITHSCORES')
  retry_ms = math.max(retry_ms, tonumber(oldest[2]) + request_window - now)
end

if token_total + token_cost > token_limit then
  local token_retry_ms = token_window
  if token_cost <= token_limit then
    local remaining = token_total
    for i = 1, #token_events, 2 do
      remaining = remaining - tonumber(string.match(token_events[i], ':(%d+)$'))
      token_retry_ms = tonumber(token_events[i + 1]) + token_window - now
      if remaining + token_cost <= token_limit then
        break
      end
    end
  end
  retry_ms = math.max(retry_ms, token_retry_ms)
end

if retry_ms > 0 then
  return {0, math.ceil(retry_ms)}
end

redis.call('ZADD', request_key, now, request_member)
redis.call('ZADD', token_key, now, token_member)
redis.call('PEXPIRE', request_key, request_window)
redis.call('PEXPIRE', token_key, token_window)
return {1, 0}
"""


@dataclass(frozen=True)
class RateLimitDecision:
    allowed: bool
    retry_after: int = 0

    def __bool__(self) -> bool:
        return self.allowed


class SlidingWindowRateLimiter:
    def __init__(
        self,
        redis: Redis,
        request_limit: int,
        token_limit: int,
        window_seconds: int,
    ) -> None:
        if min(request_limit, token_limit, window_seconds) < 1:
            raise ValueError("rate limits and window_seconds must be positive")
        self.redis = redis
        self.request_limit = request_limit
        self.token_limit = token_limit
        self.window_ms = window_seconds * 1000

    async def allow(
        self, identity: str, estimated_tokens: int = 1
    ) -> RateLimitDecision:
        if estimated_tokens < 1:
            raise ValueError("estimated_tokens must be positive")
        now_ms = int(time.time() * 1000)
        identity_key = hashlib.sha256(identity.encode("utf-8")).hexdigest()
        result = await self.redis.eval(
            _SLIDING_WINDOW_SCRIPT,
            2,
            f"rate-limit:requests:{identity_key}",
            f"rate-limit:tokens:{identity_key}",
            now_ms,
            self.window_ms,
            60000,
            self.request_limit,
            self.token_limit,
            estimated_tokens,
            f"{now_ms}:{uuid.uuid4()}",
            f"{now_ms}:{uuid.uuid4()}:{estimated_tokens}",
        )
        if isinstance(result, (list, tuple)):
            allowed = bool(result[0])
            retry_ms = int(result[1]) if len(result) > 1 else 0
            return RateLimitDecision(allowed, math.ceil(retry_ms / 1000))
        return RateLimitDecision(bool(result))


def estimate_request_tokens(body: bytes, default_completion_tokens: int = 256) -> int:
    """Estimate prompt plus requested completion tokens without counting image data."""
    try:
        payload = json.loads(body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return 1
    if not isinstance(payload, dict):
        return 1

    def content_stats(value: object) -> tuple[int, int]:
        if isinstance(value, str):
            return len(value), 0
        if isinstance(value, list):
            stats = [content_stats(item) for item in value]
            return sum(text for text, _ in stats), sum(images for _, images in stats)
        if isinstance(value, dict):
            content_type = value.get("type")
            if "image_url" in value or (
                isinstance(content_type, str)
                and content_type in {"image", "input_image"}
            ):
                return 0, 1
            if "text" in value:
                return content_stats(value["text"])
            if "content" in value:
                return content_stats(value["content"])
        return 0, 0

    if isinstance(payload.get("messages"), list):
        stats = [content_stats(message) for message in payload["messages"]]
        text_characters = sum(text for text, _ in stats)
        image_count = sum(images for _, images in stats)
    else:
        text_characters, image_count = content_stats(
            payload.get("prompt", payload.get("input", ""))
        )

    generation_request = any(
        key in payload for key in ("messages", "prompt", "input")
    )
    completion_tokens = payload.get(
        "max_completion_tokens",
        payload.get("max_tokens", default_completion_tokens if generation_request else 0),
    )
    if completion_tokens is None:
        completion_tokens = 0
    try:
        completion_tokens = max(0, int(completion_tokens))
    except (TypeError, ValueError):
        completion_tokens = 0
    prompt_tokens = math.ceil(text_characters / 4) + image_count * 256
    return max(1, prompt_tokens + completion_tokens)

