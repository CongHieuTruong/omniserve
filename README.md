# OmniServe

OmniServe is a reference stack for serving an OpenAI-compatible local LLM behind
a FastAPI gateway. It includes a vLLM production path, a naive Hugging Face
baseline for comparison, Redis rate limiting, Prometheus/Grafana monitoring,
and Kubernetes deployment examples.

## Architecture

```text
Client
  └── FastAPI Gateway :8080
      ├── Redis sliding-window rate limiter
      ├── Circuit breaker
      └── vLLM OpenAI API :8000
          └── Hugging Face model weights

Prometheus scrapes Gateway, vLLM, and NVIDIA GPU telemetry; Grafana provisions a
dashboard from it.
```

The gateway forwards `/v1/*`, streams Server-Sent Events without buffering the
full response, and closes the upstream stream when the downstream connection
ends. Redis errors fail closed with HTTP 503; exceeded limits return HTTP 429.
The in-process circuit breaker rejects calls with HTTP 503 while the upstream
is unhealthy and permits one recovery probe after its cooldown.
The gateway uses a bounded HTTP connection pool, rejects requests over its
in-flight limit with HTTP 503, and applies Redis sliding windows to both request
count and estimated tokens. Requests are limited by `X-API-Key` when provided,
otherwise by client IP; token estimates use roughly four text characters per
token, add a fixed 256-token estimate per image, and include requested output
tokens (`max_tokens`/`max_completion_tokens`, defaulting to 256 when omitted).
A UUID `X-Request-ID` is returned and propagated upstream. Each completed or
disconnected request emits one JSON log with request ID, status, gateway
overhead, TTFT, total latency, and streamed chunk count.

## Quick start

Requirements: Docker Compose v2, an NVIDIA GPU with the NVIDIA Container
Toolkit, and enough VRAM for the selected model.

1. Copy `.env.example` to `.env`.
2. Keep the `local-8gb` defaults for a small local model, or set a 24 GB
   profile as described below.
3. Start the vLLM stack:

   ```sh
   powershell -ExecutionPolicy Bypass -File .\scripts\switch-stack.ps1 -Engine vllm
   ```

   The switch script first stops all services in the OmniServe Compose project,
   including the other model engine, before starting the selected stack.
   Choose `-Engine baseline` to run the Transformers baseline instead.

   Verify `http://localhost:8080/health`, Prometheus at
   `http://localhost:9090`, and Grafana at `http://localhost:3000`, then send
   an OpenAI-compatible request:

   ```sh
   curl.exe http://localhost:8080/v1/chat/completions \
     -H "Content-Type: application/json" \
     -d '{"model":"Qwen/Qwen2.5-3B-Instruct-AWQ","messages":[{"role":"user","content":"Hello"}],"stream":true}'
   ```

The first start downloads model weights. Set `MODEL_ID` to a model available
from Hugging Face or from a mounted local cache. The GPU-enabled Compose
configuration is not expected to start on a machine without NVIDIA GPU
support.

The vLLM service exposes `/v1/chat/completions`, `/v1/models`, `/health`, and
`/metrics`; the gateway transparently proxies `/v1/*`, including image payloads,
and Prometheus scrapes the engine's metrics endpoint directly. vLLM starts with
AWQ quantization, prefix caching, and per-request timing metrics enabled. The
last flag requires the pinned vLLM 0.34.0 image; its per-request timings are
returned with API responses, while `/metrics` exposes aggregate Prometheus
series ([vLLM 0.34.0 serving options](https://docs.vllm.ai/en/v0.34.0/cli/serve/)).

### VRAM profiles

| Profile | Suggested model | GPU memory utilization | Max context | Notes |
| --- | --- | ---: | ---: | --- |
| `local-8gb` | `Qwen/Qwen2.5-3B-Instruct-AWQ` | `0.80` | `2048` | Default `.env.example`; conservative context and GPU reservation for local/WSL2 use. |
| `cloud-24gb` | `Qwen/Qwen2.5-3B-Instruct-AWQ` | `0.82` | `4096` | Set `GPU_MEMORY_UTILIZATION` and `MAX_MODEL_LEN` in `.env`; select a larger AWQ model only after validating VRAM. |

These are starting configurations, not hardware guarantees. Quantization,
batching, context length, and GPU overhead change the usable memory.

### Vision-language model

The gateway does not parse or transform chat message bodies, so OpenAI
`image_url` content (including `data:image/...;base64,...` URLs) is passed to the
selected engine unchanged. To switch vLLM to a compatible Vision-Language model,
set `MODEL_ID` to its checkpoint and keep `MODEL_QUANTIZATION=awq` only when
that checkpoint is AWQ-quantized. For example:

```dotenv
MODEL_ID=Qwen/Qwen2.5-VL-3B-Instruct-AWQ
MODEL_QUANTIZATION=awq
MAX_MODEL_LEN=2048
```

The baseline also has an opt-in `MODEL_MODE=vision` path using Transformers'
Qwen2.5-VL processor and `qwen-vl-utils` to decode OpenAI `image_url` inputs.
Its AWQ text baseline uses Transformers 4.45–4.47 to match AutoAWQ's declared
dependency range. Qwen2.5-VL requires a newer Transformers version, so select a
non-AWQ vision checkpoint and the separate vision requirements in `.env`:

```dotenv
MODEL_MODE=vision
MODEL_ID=Qwen/Qwen2.5-VL-3B-Instruct
BASELINE_REQUIREMENTS=requirements-vision.txt
```

Rebuild the baseline after changing these values. The unquantized vision model
has higher VRAM needs; validate it on hardware with sufficient memory. Requests
with external image URLs require the serving container to reach those URLs.

## Baseline A/B run

Run the naive Transformers server and gateway instead of vLLM. The switch
script stops the prior stack before starting the baseline, so both model
engines are not left running on the same GPU:

```sh
powershell -ExecutionPolicy Bypass -File .\scripts\switch-stack.ps1 -Engine baseline
```

The baseline loads the same `MODEL_ID` and serves `/v1/chat/completions`.
The Transformers backend is intentionally a basic `TextIteratorStreamer`
implementation without PagedAttention or continuous batching. Use an identical
model, prompt, token limit, GPU, and concurrency sweep when comparing it with
vLLM. Run the gateway benchmark against each stack in turn:

```sh
pip install -r benchmarks/requirements.txt
# Run the sweep script from WSL or Git Bash.
# With the vLLM stack available at localhost:8080; includes vllm bench serve.
TARGET_URL=http://localhost:8080 ENGINE=vllm \
  PROMETHEUS_URL=http://localhost:9090 OUTPUT_DIR=results/vllm \
  bash benchmarks/run_sweep.sh
# With the baseline stack available at localhost:8080:
TARGET_URL=http://localhost:8080 ENGINE=baseline RUN_VLLM_BENCH=0 \
  OUTPUT_DIR=results/baseline bash benchmarks/run_sweep.sh
python scripts/plot_benchmark.py \
  --baseline results/baseline \
  --vllm results/vllm \
  --output docs/images/benchmark-comparison.png \
  --markdown docs/images/benchmark-report.md
```

The sweep stages are 1, 10, 25, 50, 75, and 100 concurrent users; each stage
defaults to 30 seconds and can be changed with `DURATION`. Locust sends every
request through the Gateway, records TTFT at the first response byte, and
measures ITL between content-bearing SSE events. Each stage writes a normalized
`locust-<engine>-<users>.json` plus the standard Locust CSV files. The vLLM
stack additionally runs `vllm bench serve --backend openai-chat` against the
Gateway with a seeded random dataset, 256 input tokens, 128 output tokens, and
P50/P90/P99 metrics; raw results are saved as `vllm-bench-<users>.json`.
The sweep resolves `MODEL_ID` from the Gateway's `/v1/models` endpoint unless
it is explicitly set. Set `RUN_VLLM_BENCH=0` to disable the supplemental
vLLM-only run; the baseline is measured by Locust. If Prometheus is available,
`PROMETHEUS_URL` records peak KV-cache utilization for each stage.
Set `CONCURRENCY_LEVELS="1 10"` to run selected stages and `SPAWN_RATE` to
override the per-stage user ramp rate. The sweep stops with a non-zero exit if
a stage records no completed chat requests; partial SSE metrics alone are not
counted as a completed-request benchmark.

The report includes P50/P95/P99 TTFT, P50/P95 ITL and TPOT, output token and
request throughput, success/error percentages, and peak KV-cache utilization.
The concurrency knee is the first stage where KV-cache reaches 90% or p95 TTFT
rises by at least 1.5x from the previous stage; tune the factor with
`--latency-knee-factor`. Comparisons are meaningful only with matching model,
prompt/workload, token limits, GPU, and run duration.

### Benchmark results

No measurements are published yet. Populate this table from a recorded run;
do not compare results unless the model, hardware, token limits, and prompt are
the same.

| Engine | Model / GPU | Concurrent users | p95 TTFT | Mean ITL | Throughput |
| --- | --- | ---: | ---: | ---: | ---: |
| Transformers baseline | Not measured | n/a | n/a | n/a | n/a |
| vLLM | Not measured | n/a | n/a | n/a | n/a |

### Demo

Video demo: link not yet supplied. A Grafana screenshot has not been captured
from a running stack; dashboard provisioning files are in
[`monitoring/grafana/provisioning`](monitoring/grafana/provisioning/), and
evidence images belong in [`docs/images`](docs/images/).

The serving-engine choice and 8 GiB VRAM budget are documented in
[`docs/ADR-001-serving-engine-and-vram-budget.md`](docs/ADR-001-serving-engine-and-vram-budget.md).

## Kubernetes

The manifests in `k8s/` target a cluster with an NVIDIA device plugin. Apply
them with:

```sh
kubectl apply -f k8s/namespace.yaml
kubectl apply -f k8s/configmap.yaml
kubectl apply -f k8s/secrets.yaml
kubectl apply -f k8s/redis.yaml
kubectl apply -f k8s/vllm-deployment.yaml
kubectl apply -f k8s/gateway-deployment.yaml
kubectl apply -f k8s/gateway-hpa.yaml
kubectl apply -f k8s/pdb.yaml
```

Build and publish the gateway image as `omniserve-gateway:latest` (or update
the deployment image) before applying it. The gateway HPA requires the
Kubernetes Metrics Server and scales from 1 to 5 replicas on CPU and memory.
`k8s/secrets.yaml` is intentionally empty; for a gated Hugging Face model,
populate it with an `HF_TOKEN` using your cluster's secret-management process.
The vLLM PDB keeps its only replica available and therefore blocks voluntary
disruption until an operator deliberately changes the policy.
`k8s/keda-vllm-scaler.yaml` is an optional reference:
install KEDA and provide a reachable Prometheus service before applying it.
Scaling vLLM also requires enough GPU capacity and should be load-tested.
Local cluster deployment and `kubectl get pods` / `kubectl describe hpa`
evidence have not been captured; the current development environment has no
configured Kubernetes context or running Docker daemon.

The KEDA manifest is a reference only: a vLLM replica requests one GPU, so
horizontal scaling requires additional schedulable GPUs and should not be
enabled on a single-GPU 8 GB machine.

## Configuration and monitoring

Gateway settings are environment variables declared in
[`gateway/app/config.py`](gateway/app/config.py). Prometheus scrapes gateway
HTTP status counts, open SSE streams, gateway-only overhead, the vLLM latency,
queue, token, KV-cache, and preemption metrics, and GPU utilization, VRAM,
temperature, and power from `dcgm-exporter`. Grafana auto-loads its datasource
and dashboard, with sections for Concurrency & Queue, Latency Percentiles, and
GPU & KV-Cache Saturation. The provisioned Prometheus rules alert on KV-cache
usage above 90% for 30 seconds, vLLM p95 TTFT over 2 seconds, and a queue above
20 requests.

The default Compose stack uses NVIDIA DCGM Exporter. If DCGM telemetry is not
available in a WSL2 environment but `nvidia-smi` works, use the lightweight
fallback exporter instead:

```sh
docker compose down
docker compose -f docker-compose.yml -f docker-compose.gpu-fallback.yml up --build
```

The fallback exports the same GPU utilization, framebuffer use, temperature,
and power metric names. Sensors that `nvidia-smi` reports as unsupported are
marked unavailable; a failed GPU query returns a failed Prometheus scrape
rather than fabricated values. Both exporter options require NVIDIA Container
Toolkit GPU access.

The rate limiter is a Redis-atomic sliding window keyed by a SHA-256 digest of
the API key or client IP. `RATE_LIMIT_REQUESTS` and
`RATE_LIMIT_WINDOW_SECONDS` configure the request-count window;
`RATE_LIMIT_TOKENS_PER_MINUTE` configures the token quota over a fixed 60-second
window. `MAX_IN_FLIGHT_REQUESTS` sets the fail-fast concurrency cap,
`UPSTREAM_TIMEOUT` configures the upstream timeout, and `HTTP_MAX_CONNECTIONS`,
`HTTP_MAX_KEEPALIVE_CONNECTIONS`, and `HTTP_KEEPALIVE_EXPIRY` configure the
`httpx` pool. The breaker and in-flight cap are process-local; each gateway
replica maintains separate state, while rate-limit counters are shared through
Redis.

## Development

```sh
pip install -r gateway/requirements-dev.txt
PYTHONPATH=gateway pytest gateway/tests
ruff check gateway baseline benchmarks
python -m mypy gateway/app scripts/plot_benchmark.py
```

CI runs Ruff, targeted mypy checks, the pytest suites, Docker image builds,
Compose configuration checks, and kubeconform validation for all manifests in
`k8s/`.

## Already implemented

- **FR-1.2:** Separate Hugging Face/Transformers FastAPI baseline with
  `TextIteratorStreamer` is present; its Compose file is a separate benchmark
  stack. This pass adds runtime-selectable Qwen vision preprocessing and tests.
- **FR-1.3 gateway passthrough:** Already present: the gateway forwards request
  bodies unchanged. This pass adds an assertion that `image_url`/base64 payloads
  reach the upstream unchanged.
