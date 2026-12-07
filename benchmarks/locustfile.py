import json
import os
import time

from locust import HttpUser, between, task

MODEL_ID = os.getenv("MODEL_ID", "Qwen/Qwen2.5-3B-Instruct-AWQ")
PROMPT = os.getenv("BENCHMARK_PROMPT", "Explain what a sliding window rate limiter is.")


class StreamingChatUser(HttpUser):
    wait_time = between(0.1, 0.5)

    @task
    def stream_chat(self) -> None:
        payload = {
            "model": MODEL_ID,
            "messages": [{"role": "user", "content": PROMPT}],
            "max_tokens": int(os.getenv("BENCHMARK_MAX_TOKENS", "128")),
            "stream": True,
        }
        started = time.perf_counter()
        previous_token = None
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

            response.success()
            for raw_line in response.iter_lines():
                line = raw_line.decode("utf-8") if isinstance(raw_line, bytes) else raw_line
                if not line.startswith("data: ") or line == "data: [DONE]":
                    continue
                try:
                    event = json.loads(line[6:])
                    choices = event.get("choices", [])
                    content = choices[0].get("delta", {}).get("content", "")
                except (json.JSONDecodeError, IndexError, AttributeError):
                    continue
                if not content:
                    continue
                now = time.perf_counter()
                if previous_token is None:
                    self.environment.events.request.fire(
                        request_type="METRIC",
                        name="TTFT",
                        response_time=(now - started) * 1000,
                        response_length=0,
                        exception=None,
                        context={},
                        start_time=time.time(),
                    )
                else:
                    self.environment.events.request.fire(
                        request_type="METRIC",
                        name="ITL",
                        response_time=(now - previous_token) * 1000,
                        response_length=0,
                        exception=None,
                        context={},
                        start_time=time.time(),
                    )
                previous_token = now

