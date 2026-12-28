from __future__ import annotations

import hashlib
import json
import re
from collections import OrderedDict
from threading import Lock
from typing import Any

import httpx
from mcp.server.fastmcp import FastMCP

from gateway.app.config import Settings, get_settings

mcp = FastMCP("omniserve-safe-ops")
_SAFE_FIELDS = (
    "rate_limit_requests",
    "rate_limit_window_seconds",
    "rate_limit_tokens_per_minute",
    "circuit_failure_threshold",
    "circuit_recovery_seconds",
    "upstream_timeout",
    "http_max_connections",
    "http_max_keepalive_connections",
    "http_keepalive_expiry",
    "max_in_flight_requests",
)
_IDEMPOTENCY_KEY = re.compile(r"[A-Za-z0-9._:-]{1,128}\Z")
_IDEMPOTENCY_CACHE: OrderedDict[str, tuple[str, dict[str, Any]]] = OrderedDict()
_IDEMPOTENCY_CACHE_SIZE = 128
_IDEMPOTENCY_LOCK = Lock()


def _safe_config(settings: Settings) -> dict[str, int | float]:
    return {field: getattr(settings, field) for field in _SAFE_FIELDS}


@mcp.tool()
def inspect_safe_config() -> dict[str, object]:
    """Return allowlisted non-secret gateway settings; never expose URLs or tokens."""
    return {"config": _safe_config(get_settings())}


@mcp.tool()
async def probe_gateway_health() -> dict[str, bool | int]:
    """Probe the local gateway health endpoint with a bounded timeout."""
    timeout = httpx.Timeout(2.0, connect=0.5)
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.get("http://127.0.0.1:8080/health")
    return {"reachable": True, "healthy": response.is_success, "status_code": response.status_code}


@mcp.tool()
def dry_run_gateway_config(
    changes: dict[str, Any],
    idempotency_key: str,
    dry_run: bool = True,
) -> dict[str, Any]:
    """Validate allowlisted settings only; never apply configuration changes."""
    if dry_run is not True:
        raise ValueError("Only dry_run=true is supported; this server never applies changes.")
    if not _IDEMPOTENCY_KEY.fullmatch(idempotency_key):
        raise ValueError("idempotency_key must be 1-128 safe ASCII characters.")
    unexpected = sorted(set(changes) - set(_SAFE_FIELDS))
    if unexpected:
        raise ValueError(f"Unsupported configuration fields: {', '.join(unexpected)}")

    fingerprint = hashlib.sha256(
        json.dumps(changes, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    with _IDEMPOTENCY_LOCK:
        cached = _IDEMPOTENCY_CACHE.get(idempotency_key)
        if cached is not None:
            if cached[0] != fingerprint:
                raise ValueError("idempotency_key was already used for different input.")
            _IDEMPOTENCY_CACHE.move_to_end(idempotency_key)
            return cached[1].copy()

        settings = Settings.model_validate({**get_settings().model_dump(), **changes})
        result = {
            "dry_run": True,
            "applied": False,
            "idempotency_key": idempotency_key,
            "candidate": _safe_config(settings),
        }
        _IDEMPOTENCY_CACHE[idempotency_key] = (fingerprint, result)
        if len(_IDEMPOTENCY_CACHE) > _IDEMPOTENCY_CACHE_SIZE:
            _IDEMPOTENCY_CACHE.popitem(last=False)
        return result.copy()


if __name__ == "__main__":
    mcp.run()
