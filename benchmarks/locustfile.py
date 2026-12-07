import json
import math
import os
import time
from pathlib import Path
from typing import Any
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import urlopen

from locust import HttpUser, between, events, task

MODEL_ID = os.getenv("MODEL_ID", "Qwen/Qwen2.5-3B-Instruct-AWQ")
PROMPT = os.getenv("BENCHMARK_PROMPT", "Explain what a sliding window rate limiter is.")
TTFT_SAMPLES: list[float] = []
ITL_SAMPLES: list[float] = []
TPOT_SAMPLES: list[float] = []
OUTPUT_TOKENS: list[int] = []
EXACT_OUTPUT_TOKEN_REQUESTS = 0
ESTIMATED_OUTPUT_TOKEN_REQUESTS = 0
TEST_STARTED_AT: float | None = None


def percentile(values: list[float], quantile: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * quantile
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    fraction = position - lower
    return ordered[lower] * (1 - fraction) + ordered[upper] * fraction


def _record_metric(user: HttpUser, name: str, value_ms: float) -> None:
    samples = TTFT_SAMPLES if name == "TTFT" else ITL_SAMPLES
    if name == "TPOT":
        samples = TPOT_SAMPLES
    samples.append(value_ms)
    user.environment.events.request.fire(
        request_type="METRIC",
        name=name,
        response_time=value_ms,
        response_length=0,
        exception=None,
        context={},
        start_time=time.time(),
    )


def _frame_payload(frame: bytes) -> dict[str, Any] | None:
    data = b"\n".join(
        line[5:].lstrip()
        for line in frame.splitlines()
        if line.startswith(b"data:")
    )
    if not data or data == b"[DONE]":
        return None
    try:
        payload = json.loads(data)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def _kv_cache_peak() -> tuple[float | None, str | None]:
    prometheus_url = os.getenv("PROMETHEUS_URL")
    if not prometheus_url:
        return None, "PROMETHEUS_URL is not configured"
    duration = os.getenv("DURATION", "30s")
    query = f"max_over_time(vllm:kv_cache_usage_perc[{duration}])"
    url = f"{prometheus_url.rstrip('/')}/api/v1/query?{urlencode({'query': query})}"
    try:
        with urlopen(url, timeout=3) as response:
            result = json.load(response)
    except (URLError, TimeoutError, json.JSONDecodeError) as exc:
        return None, f"Prometheus query failed: {exc}"
    if result.get("status") != "success":
        return None, "Prometheus returned a failed query status"
    values = [
        float(item["value"][1])
        for item in result.get("data", {}).get("result", [])
        if len(item.get("value", [])) == 2
    ]
    return (max(values), None) if values else (None, "KV-cache metric was unavailable")


@events.test_start.add_listener
def reset_measurements(environment, **kwargs) -> None:
    del environment, kwargs
    global TEST_STARTED_AT
    TTFT_SAMPLES.clear()
    ITL_SAMPLES.clear()
    TPOT_SAMPLES.clear()
    OUTPUT_TOKENS.clear()
    global EXACT_OUTPUT_TOKEN_REQUESTS, ESTIMATED_OUTPUT_TOKEN_REQUESTS
    EXACT_OUTPUT_TOKEN_REQUESTS = 0
    ESTIMATED_OUTPUT_TOKEN_REQUESTS = 0
    TEST_STARTED_AT = time.perf_counter()


@events.test_stop.add_listener
def write_benchmark_result(environment, **kwargs) -> None:
    del kwargs
    result_path = os.getenv("BENCHMARK_RESULT_JSON")
    if not result_path:
        return
    elapsed = max(time.perf_counter() - (TEST_STARTED_AT or time.perf_counter()), 0.001)
    request_stats = next(
        (
            entry
            for entry in environment.runner.stats.entries.values()
            if entry.name == "chat-completions"
        ),
        None,
    )
    total_requests = request_stats.num_requests if request_stats else 0
    failures = request_stats.num_failures if request_stats else 0
    successes = max(total_requests - failures, 0)
    cache_peak, cache_error = _kv_cache_peak()
    if EXACT_OUTPUT_TOKEN_REQUESTS and ESTIMATED_OUTPUT_TOKEN_REQUESTS:
        token_count_source = "mixed_exact_usage_and_content_event_estimate"
    elif EXACT_OUTPUT_TOKEN_REQUESTS:
        token_count_source = "exact_stream_usage"
    else:
        token_count_source = "content_event_estimate"
    result = {
        "schema_version": 1,
        "engine": os.getenv("BENCHMARK_ENGINE", "unspecified"),
        "concurrency": int(os.getenv("BENCHMARK_CONCURRENCY", "0")),
        "duration_seconds": round(elapsed, 3),
        "workload": {
            "model": MODEL_ID,
            "input_prompt": PROMPT,
            "max_output_tokens": int(os.getenv("BENCHMARK_MAX_TOKENS", "128")),
        },
        "requests": {
            "total": total_requests,
            "successful": successes,
            "failed": failures,
            "success_rate_percent": successes / total_requests * 100
            if total_requests
            else 0.0,
            "error_rate_percent": failures / total_requests * 100
            if total_requests
            else 0.0,
            "throughput_rps": total_requests / elapsed,
        },
        "ttft_ms": {
            "p50": percentile(TTFT_SAMPLES, 0.50),
            "p95": percentile(TTFT_SAMPLES, 0.95),
            "p99": percentile(TTFT_SAMPLES, 0.99),
        },
        "itl_ms": {
            "p50": percentile(ITL_SAMPLES, 0.50),
            "p95": percentile(ITL_SAMPLES, 0.95),
        },
        "tpot_ms": {
            "p50": percentile(TPOT_SAMPLES, 0.50),
            "p95": percentile(TPOT_SAMPLES, 0.95),
        },
        "output_tokens": {
            "total": sum(OUTPUT_TOKENS),
            "throughput_tps": sum(OUTPUT_TOKENS) / elapsed,
            "count_source": token_count_source,
        },
        "kv_cache_peak": cache_peak,
        "kv_cache_error": cache_error,
    }
    output = Path(result_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


class StreamingChatUser(HttpUser):
    wait_time = between(0.1, 0.5)

    @task
    def stream_chat(self) -> None:
        payload = {
            "model": MODEL_ID,
            "messages": [{"role": "user", "content": PROMPT}],
            "max_tokens": int(os.getenv("BENCHMARK_MAX_TOKENS", "128")),
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        started = time.perf_counter()
        first_byte_at = None
        first_content_at = None
        previous_content_at = None
        completion_tokens = None
        content_events = 0
        complete = False
        pending = bytearray()

        with self.client.post(
            "/v1/chat/completions",
            json=payload,
            stream=True,
            catch_response=True,
            name="chat-completions",
        ) as response:
            if response.status_code != 200:
                response.failure(f"unexpected status {response.status_code}")
                return

            try:
                for chunk in response.iter_content(chunk_size=8192):
                    if not chunk:
                        continue
                    now = time.perf_counter()
                    if first_byte_at is None:
                        first_byte_at = now
                        _record_metric(self, "TTFT", (now - started) * 1000)
                    pending.extend(chunk)

                    while b"\n\n" in pending or b"\r\n\r\n" in pending:
                        separators = [
                            (pending.find(b"\n\n"), 2),
                            (pending.find(b"\r\n\r\n"), 4),
                        ]
                        separators = [item for item in separators if item[0] >= 0]
                        position, width = min(separators)
                        frame = bytes(pending[:position])
                        del pending[: position + width]
                        payload_event = _frame_payload(frame)
                        if payload_event is None:
                            if b"[DONE]" in frame:
                                complete = True
                                break
                            continue

                        usage = payload_event.get("usage")
                        if isinstance(usage, dict):
                            try:
                                completion_tokens = int(usage["completion_tokens"])
                            except (KeyError, TypeError, ValueError):
                                pass
                        choices = payload_event.get("choices", [])
                        if not isinstance(choices, list):
                            continue
                        content = "".join(
                            choice.get("delta", {}).get("content", "")
                            for choice in choices
                            if isinstance(choice, dict)
                            and isinstance(choice.get("delta"), dict)
                            and isinstance(
                                choice.get("delta", {}).get("content", ""), str
                            )
                        )
                        if content:
                            content_events += 1
                            if first_content_at is None:
                                first_content_at = now
                            elif previous_content_at is not None:
                                _record_metric(
                                    self,
                                    "ITL",
                                    (now - previous_content_at) * 1000,
                                )
                            previous_content_at = now
                    if complete:
                        break
            except OSError as exc:
                response.failure(f"SSE stream read failed: {exc}")
                return

            if not complete:
                response.failure("SSE stream ended before the [DONE] event")
                return
            response.success()

        ended = time.perf_counter()
        token_count = (
            completion_tokens if completion_tokens is not None else content_events
        )
        global EXACT_OUTPUT_TOKEN_REQUESTS, ESTIMATED_OUTPUT_TOKEN_REQUESTS
        if completion_tokens is not None:
            EXACT_OUTPUT_TOKEN_REQUESTS += 1
        else:
            ESTIMATED_OUTPUT_TOKEN_REQUESTS += 1
        OUTPUT_TOKENS.append(token_count)
        if first_content_at is not None and token_count > 1:
            _record_metric(
                self,
                "TPOT",
                (ended - first_content_at) * 1000 / (token_count - 1),
            )
