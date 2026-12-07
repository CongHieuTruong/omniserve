import json
import logging
import time
import uuid

from prometheus_client import Counter, Histogram
from starlette.types import ASGIApp, Message, Receive, Scope, Send

logger = logging.getLogger("omniserve.gateway")
REQUESTS = Counter(
    "gateway_requests_total", "HTTP requests handled by the gateway", ("status",)
)
GATEWAY_OVERHEAD = Histogram(
    "gateway_overhead_seconds", "Time spent by the gateway excluding upstream work"
)


class RequestLoggingMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(
        self, scope: Scope, receive: Receive, send: Send
    ) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        incoming_id = next(
            (
                value
                for name, value in scope.get("headers", [])
                if name.lower() == b"x-request-id"
            ),
            b"",
        )
        try:
            request_id = str(uuid.UUID(incoming_id.decode("ascii")))
        except (UnicodeDecodeError, ValueError, AttributeError):
            request_id = str(uuid.uuid4())

        state = scope.setdefault("state", {})
        if not isinstance(state, dict):
            state = {}
            scope["state"] = state
        started = time.perf_counter()
        state["request_id"] = request_id
        state["request_started_at"] = started
        status_code = 500

        async def send_with_request_id(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
                REQUESTS.labels(status=str(status_code)).inc()
                headers = [
                    (name, value)
                    for name, value in message.get("headers", [])
                    if name.lower() != b"x-request-id"
                ]
                headers.append((b"x-request-id", request_id.encode("ascii")))
                message["headers"] = headers
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        finally:
            total_latency_ms = (time.perf_counter() - started) * 1000
            upstream_elapsed_ms = state.get("upstream_elapsed_ms")
            gateway_overhead_ms = (
                max(0.0, total_latency_ms - float(upstream_elapsed_ms))
                if upstream_elapsed_ms is not None
                else total_latency_ms
            )
            GATEWAY_OVERHEAD.observe(gateway_overhead_ms / 1000)
            record = {
                "request_id": request_id,
                "status_code": status_code,
                "gateway_overhead_ms": round(gateway_overhead_ms, 3),
                "ttft_ms": (
                    round(float(state["ttft_ms"]), 3)
                    if state.get("ttft_ms") is not None
                    else None
                ),
                "total_latency_ms": round(total_latency_ms, 3),
                "streamed_chunks": int(state.get("streamed_chunks", 0)),
            }
            logger.info(json.dumps(record, separators=(",", ":")))
