# OmniServe

OmniServe is a reference stack for serving an OpenAI-compatible local LLM or
vision-language model behind an async FastAPI gateway. It pairs a **vLLM**
production engine (`PagedAttention`, continuous batching, prefix caching) with a
naive **Hugging Face Transformers** A/B baseline, **Redis** atomic sliding-window
rate limiting, **Prometheus/Grafana** telemetry (including an `nvidia-smi` WSL2
fallback exporter), a **Locust + `vllm bench serve`** benchmark suite, and
CI-validated **Kubernetes** manifests.

> **Agentic engineering:** [docs/AGENTIC_WORKFLOW.md](docs/AGENTIC_WORKFLOW.md) describes the portable `AGENTS.md` baseline, scoped Copilot and Antigravity adapters, and the shared verification gate.
> Keep plans reviewable and isolate independent work.
> Run `python scripts/verify.py` before handing off changes.

## Architecture

```text
Client (OpenAI API: text or image_url/base64)
  └── FastAPI Gateway :8080
      ├── RequestLoggingMiddleware (UUID X-Request-ID, JSON metrics, overhead)
      ├── Redis sliding-window rate limiter (request count + estimated tokens)
      ├── Process-local AdmissionController (bounded in-flight cap)
      ├── Process-local CircuitBreaker (5 failures / 15s cooldown + 1 probe)
      └── Bounded httpx pool ──► Model Server :8000 (1 active engine per GPU)
                                 ├── vLLM OpenAI API (production path)
                                 └── Transformers baseline (A/B comparison)

Prometheus :9090 scrapes Gateway :8080, vLLM :8000, and GPU Exporter :9400;
Grafana :3000 provisions dashboards and alert rules automatically.
```

### Optional Hybrid RAG module

The `rag` Compose profile adds a separate FastAPI service, PostgreSQL/pgvector,
and a minimal Next.js UI without inserting RAG work into the existing model
proxy path. It embeds Vietnamese and English text with FastEmbed
(`intfloat/multilingual-e5-small`), stores 384-dimensional vectors, and fuses
pgvector cosine-nearest results with PostgreSQL full-text results using
reciprocal rank fusion.

Start the standard OmniServe stack and the optional RAG services:

```powershell
docker compose --profile rag up --build
```

Open the UI at `http://localhost:3001`; the RAG API listens on
`http://localhost:8090`. For non-demo use, set `RAG_DB_PASSWORD` before starting
Compose and configure `RAG_LLM_API_KEY` only when the model endpoint requires it.
The RAG chat request uses the configured local OpenAI-compatible gateway and the
vLLM Hermes tool-call parser; the only callable model tool is the allowlisted
`search_documents`. The standalone MCP stdio adapter exposes that same bounded
search capability:

```powershell
$env:RAG_API_URL = "http://localhost:8090"
python -m rag.mcp_server
```

The module contract is `POST /api/documents` to index text,
`POST /api/search` for hybrid retrieval, and `POST /api/chat` for grounded
answers and citations. Request validation returns `422`; database failures
return `503`; model failures return `502` and model timeouts return `504`.
Upstream model calls are bounded by `RAG_REQUEST_TIMEOUT_SECONDS` (default
30 seconds), and database operations by `RAG_DATABASE_TIMEOUT_SECONDS` (default
5 seconds). Embeddings run locally on CPU; the first startup downloads the
configured embedding model.

Run the golden-set evaluation against a started RAG stack:

```powershell
python -m rag.eval.evaluate --base-url http://localhost:8090 --report results/rag-eval.json
```

It reports retrieval hit rate, answer keyword accuracy, and chat latency p50/p95.
The CPU-safe verification gate covers deterministic unit/API tests; live
PostgreSQL, model, UI container, and GPU/load checks remain separate.

### Request lifecycle & protection layers

1. **Request correlation & telemetry ([`request_logging.py`](gateway/app/request_logging.py)):**
   Validates or generates a UUID `X-Request-ID`, propagates it upstream, and
   emits one structured JSON log per completed or disconnected request with
   `status_code`, `gateway_overhead_ms`, `ttft_ms`, `total_latency_ms`, and
   `streamed_chunks`.
2. **Atomic dual sliding-window rate limiting ([`rate_limiter.py`](gateway/app/rate_limiter.py)):**
   Keys requests by a SHA-256 digest of `X-API-Key` (falling back to client IP)
   and executes a single atomic Redis Lua script (`ZREMRANGEBYSCORE` / `ZADD`)
   across both request count and estimated tokens (`ceil(text_chars / 4) + 256`
   per image + `max_tokens`/`max_completion_tokens`, defaulting to `256` when
   omitted). Exceeded quotas return HTTP `429` with `Retry-After`; Redis errors
   fail closed with HTTP `503`.
3. **Fail-fast admission control ([`admission.py`](gateway/app/admission.py)):**
   Caps concurrent in-flight requests per gateway process (`MAX_IN_FLIGHT_REQUESTS`,
   default `100`) and rejects overflow immediately with HTTP `503` (`Retry-After: 1`)
   instead of queueing unbounded memory. For SSE responses, slots are held until
   the stream closes or disconnects.
4. **Upstream circuit breaking ([`circuit_breaker.py`](gateway/app/circuit_breaker.py)):**
   Opens for `15s` after `5` consecutive upstream `5xx` responses, timeouts, or
   connection failures, failing fast with HTTP `503` and permitting one recovery
   probe after cooldown.
5. **Unbuffered SSE streaming proxy ([`proxy.py`](gateway/app/proxy.py)):**
   Forwards `/v1/*` payloads unchanged (including multimodal `image_url` /
   base64 inputs), streams SSE chunks with `cache-control: no-cache` and
   `x-accel-buffering: no`, records TTFT on the first SSE frame carrying non-empty
   `delta.content`, and closes the upstream `httpx` stream immediately when a
   downstream client disconnects.

---

## Benchmark results & bottleneck analysis

All measurements below were collected on an **8 GB NVIDIA RTX 5070 Laptop GPU**
serving **`Qwen/Qwen2.5-3B-Instruct-AWQ`** (`GPU_MEMORY_UTILIZATION=0.80`,
`MAX_MODEL_LEN=2048`) behind the FastAPI Gateway (`localhost:8080`) using
[`benchmarks/run_sweep.sh`](benchmarks/run_sweep.sh).

### 1. Gateway A/B sweep (`Locust`, `stream=true`, `max_tokens=128`, 30s stages)

Workload: repeated chat prompt (`"Explain what a sliding window rate limiter is."`)
with gateway rate-limit thresholds raised in `.env` so sweeps measure engine
saturation rather than HTTP `429` throttling.

| Engine | Concurrent users | Completed (30s) | Req/s | Output tok/s | TTFT P50 / P95 (ms) | ITL P50 (ms) | Success % |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Transformers baseline** | 1 | 6 | 0.20 | 25.4 | 42.0 / 55.7 | 31.1 | 100.0% |
| **Transformers baseline** | 10 *(30s)* | 0 | 0.00 | 0.0 | 1,042.4 / 1,116.8 | 1,089.7 | 0.0% |
| **Transformers baseline** | 10 *(180s probe)* | 0 | 0.00 | 0.0 | 2,165.5 / 2,209.4 | 2,454.7 | 0.0% |
| **vLLM** | 1 | 21 | 0.70 | 89.5 | 27.4 / 112.0 | 9.2 | 100.0% |
| **vLLM** | 10 | 232 | 7.69 | 984.2 | 31.4 / 41.0 | 7.1 | 100.0% |
| **vLLM** | 25 | 463 | 15.26 | 1,952.7 | 42.5 / 201.3 | 9.1 | 100.0% |
| **vLLM** | 50 | 650 | 21.41 | 2,741.0 | 78.2 / 175.3 | 14.4 | 100.0% |
| **vLLM** | 75 | 750 | 24.56 | 3,144.0 | 147.8 / 496.7 | 19.0 | 100.0% |
| **vLLM** *(sweep)* | 100 | 705 | 22.98 | 2,941.9 | 212.7 / 460.3 | 24.5 | 100.0% |
| **vLLM** *(repeat-1)* | 100 | 764 | 25.06 | 3,207.4 | 220.2 / 655.9 | 23.8 | 100.0% |
| **vLLM** *(repeat-2)* | 100 | 800 | 26.12 | 3,343.4 | 221.6 / 666.6 | 24.0 | 100.0% |
| **vLLM** *(repeat-3)* | 100 | 764 | 25.01 | 3,201.5 | 203.9 / 656.2 | 24.1 | 100.0% |

### 2. Uncached burst stress test (`vllm bench serve` through Gateway)

Workload: `100` random prompts (`256` input tokens, `128` output tokens,
`request_rate=inf`) sent through `http://gateway:8080/v1/chat/completions`,
isolating uncached prefill and burst queueing without prefix-cache hits.

| Max concurrency | Completed | Req/s | Output tok/s | TTFT P50 / P99 (ms) | ITL P50 (ms) | E2EL P50 (ms) |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 100 | 1.02 | 130.6 | 57.3 / 109.4 | 6.8 | 922.4 |
| 10 | 100 | 9.32 | 1,192.9 | 63.2 / 225.0 | 7.7 | 1,039.8 |
| 25 | 100 | 10.85 | 1,388.3 | 696.7 / 1,232.2 | 9.7 | 2,233.9 |
| 50 | 100 | 12.30 | 1,574.7 | 1,187.4 / 2,227.3 | 15.5 | 4,023.5 |
| 75 | 100 | 12.08 | 1,545.8 | 1,510.4 / 3,468.9 | 20.6 | 6,312.6 |
| 100 | 100 | 12.86 | 1,646.6 | 2,501.6 / 4,470.5 | 26.7 | 7,688.1 |

### 3. Key findings & where the bottleneck lies

- **Why the Transformers baseline stalls at 10 users:** Because each request invokes
  `model.generate()` independently (`batch=1`) without PagedAttention or
  continuous batching, concurrent requests contend on GPU weights and CUDA
  execution. Median ITL degraded from `31.1 ms` (1 user) to `1,089.7 ms` (30s run)
  and `2,454.7 ms` (180s probe), yielding `0` completed requests inside the window.
- **Why scaling bottleneck at 75–100 users is GPU compute/memory bandwidth, not Redis:**
  In the 100-client Locust sweep (`repeat-1`: `25.06 req/s`, `3,207.4 tok/s`,
  `655.9 ms` p95 TTFT), HTTP/Redis request setup through the gateway (`POST` header
  round-trip) measured `11 ms` median (`27.16 ms` mean) at `~25 req/s` — trivial
  load for Redis. Meanwhile, vLLM output throughput plateaued between `75` and `100`
  clients (`~3.14–3.34k tok/s`) while median ITL climbed `~3.4x` (`7.1 ms → 23.8–24.5 ms`)
  due to batched decode memory-bandwidth saturation, and prefill/queueing contention
  pushed p95 TTFT to `656 ms` (and `2,501.6 ms` p50 under `256`-token uncached bursts).
- **Measurement caveats:** Local `results/` artifacts are gitignored and can be
  regenerated on GPU hardware with `benchmarks/run_sweep.sh`. In the saved sweeps
  above, `kv_cache_peak` recorded `null` because `PROMETHEUS_URL` was not wired
  into those runs; live KV-cache saturation is monitored separately via Prometheus/Grafana.

The serving-engine selection and 8 GiB VRAM budget calculation are documented in
[`docs/ADR-001-serving-engine-and-vram-budget.md`](docs/ADR-001-serving-engine-and-vram-budget.md).

---

## Quick start

Requirements: Docker Compose v2, an NVIDIA GPU with the NVIDIA Container Toolkit,
and sufficient VRAM for the selected checkpoint.

1. Copy `.env.example` to `.env`.
2. Keep the `local-8gb` defaults for an 8 GB GPU, or configure the `cloud-24gb` profile below.
3. Start the vLLM stack (stops any previously running engine stack first so both
   engines never contend for the same GPU):

   ```sh
   powershell -ExecutionPolicy Bypass -File .\scripts\switch-stack.ps1 -Engine vllm
   ```

   Choose `-Engine baseline` to run the Transformers baseline instead.

   Verify `http://localhost:8080/health`, Prometheus at `http://localhost:9090`,
   and Grafana at `http://localhost:3000`, then send an OpenAI-compatible request:

   ```sh
   curl.exe http://localhost:8080/v1/chat/completions \
     -H "Content-Type: application/json" \
     -d '{"model":"Qwen/Qwen2.5-3B-Instruct-AWQ","messages":[{"role":"user","content":"Hello"}],"stream":true}'
   ```

The first startup downloads model weights into the `hf-cache` volume (or uses a
mounted Hugging Face cache). vLLM starts with AWQ quantization, `--enable-prefix-caching`,
and `--enable-per-request-metrics` on the pinned `vllm/vllm-openai:v0.34.0` image
([vLLM 0.34.0 serving options](https://docs.vllm.ai/en/v0.34.0/cli/serve/)).

### VRAM profiles

| Profile | Suggested model | GPU memory utilization | Max context | Notes |
| --- | --- | ---: | ---: | --- |
| `local-8gb` | `Qwen/Qwen2.5-3B-Instruct-AWQ` | `0.80` | `2048` | Default `.env.example`; ~6554 MiB target on an 8192 MiB card, leaving ~1638 MiB OS/display headroom. |
| `cloud-24gb` | `Qwen/Qwen2.5-3B-Instruct-AWQ` | `0.82` | `4096` | Set `GPU_MEMORY_UTILIZATION` and `MAX_MODEL_LEN` in `.env`; validate VRAM before selecting larger AWQ weights. |

### Vision-language model

Because the gateway proxies `/v1/*` request bodies unchanged, OpenAI `image_url`
content (including `data:image/...;base64,...` data URIs) passes straight to the
active engine without gateway re-encoding, and [`estimate_request_tokens`](gateway/app/rate_limiter.py)
charges a fixed `256` tokens per image instead of counting base64 characters.

To run a vision checkpoint on vLLM:

```dotenv
MODEL_ID=Qwen/Qwen2.5-VL-3B-Instruct-AWQ
MODEL_QUANTIZATION=awq
MAX_MODEL_LEN=2048
```

To run the Transformers baseline in vision mode (using [`baseline/multimodal.py`](baseline/multimodal.py)
and `qwen-vl-utils` with a non-AWQ checkpoint because AutoAWQ pins Transformers `4.45–4.47`):

```dotenv
MODEL_MODE=vision
MODEL_ID=Qwen/Qwen2.5-VL-3B-Instruct
BASELINE_REQUIREMENTS=requirements-vision.txt
```

Rebuild the baseline image after changing `BASELINE_REQUIREMENTS`.

---

## Reproducing the A/B benchmark

```sh
pip install -r benchmarks/requirements.txt

# 1. Start vLLM stack and sweep concurrency 1 10 25 50 75 100 (raise RATE_LIMIT_* in .env for high-RPS sweeps)
TARGET_URL=http://localhost:8080 ENGINE=vllm \
  PROMETHEUS_URL=http://localhost:9090 OUTPUT_DIR=results/vllm \
  bash benchmarks/run_sweep.sh

# 2. Switch to baseline stack (stops vLLM first) and sweep with RUN_VLLM_BENCH=0
powershell -ExecutionPolicy Bypass -File .\scripts\switch-stack.ps1 -Engine baseline
TARGET_URL=http://localhost:8080 ENGINE=baseline RUN_VLLM_BENCH=0 \
  OUTPUT_DIR=results/baseline bash benchmarks/run_sweep.sh

# 3. Generate 6-panel chart + Markdown summary with automatic concurrency-knee detection
python scripts/plot_benchmark.py \
  --baseline results/baseline \
  --vllm results/vllm \
  --output docs/images/benchmark-comparison.png \
  --markdown docs/images/benchmark-report.md
```

The concurrency knee detector in [`scripts/plot_benchmark.py`](scripts/plot_benchmark.py)
flags the first concurrency level where KV-cache utilization reaches `90%` or
`p95` TTFT increases by at least `1.5x` (`--latency-knee-factor`) from the prior stage.

---

## Configuration & observability

Gateway settings are declared via Pydantic in [`gateway/app/config.py`](gateway/app/config.py):

- **Rate limiting:** `RATE_LIMIT_REQUESTS` (`60`), `RATE_LIMIT_WINDOW_SECONDS` (`60`),
  `RATE_LIMIT_TOKENS_PER_MINUTE` (`30000`).
- **Backpressure & resilience:** `MAX_IN_FLIGHT_REQUESTS` (`100`), `CIRCUIT_FAILURE_THRESHOLD` (`5`),
  `CIRCUIT_RECOVERY_SECONDS` (`15`), `UPSTREAM_TIMEOUT` (`300`).
- **Connection pooling:** `HTTP_MAX_CONNECTIONS` (`200`), `HTTP_MAX_KEEPALIVE_CONNECTIONS` (`20`),
  `HTTP_KEEPALIVE_EXPIRY` (`5`).

Prometheus ([`prometheus.yml`](monitoring/prometheus/prometheus.yml)) scrapes
every `5s` across three tiers:

1. **Gateway (`gateway:8080/metrics`):** HTTP request counts by status, open SSE
   streams (`gateway_active_streams`), gateway-only overhead (`gateway_overhead_seconds`),
   and TTFT (`gateway_time_to_first_token_seconds`).
2. **Engine (`vllm:8000/metrics`):** TTFT, ITL, TPOT, E2E latency histograms,
   running/waiting queue depth, token rates, KV-cache utilization, and preemptions.
3. **GPU (`gpu-exporter:9400/metrics`):** NVIDIA DCGM Exporter metrics, or a
   lightweight `nvidia-smi` fallback ([`nvidia_smi_exporter.py`](monitoring/gpu/nvidia_smi_exporter.py))
   that exports matching `DCGM_FI_DEV_*` series for WSL2 environments where DCGM is
   unavailable:

   ```sh
   docker compose down
   docker compose -f docker-compose.yml -f docker-compose.gpu-fallback.yml up --build
   ```

Grafana auto-provisions the Prometheus datasource and the [`omniserve.json`](monitoring/grafana/provisioning/dashboards/omniserve.json)
dashboard (*Concurrency & Queue*, *Latency Percentiles*, *GPU & KV-Cache Saturation*).
Alert rules in [`alerts.yml`](monitoring/prometheus/alerts.yml) fire on KV-cache
usage `> 90%` (`30s`), `p95` TTFT `> 2s` (`1m`), or `vllm:num_requests_waiting > 20` (`30s`).

---

## Kubernetes deployment

Manifests in [`k8s/`](k8s/) target a cluster with the NVIDIA device plugin:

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

- Build and publish the gateway image as `omniserve-gateway:latest` (or update
  the image reference in [`k8s/gateway-deployment.yaml`](k8s/gateway-deployment.yaml)).
- [`k8s/gateway-hpa.yaml`](k8s/gateway-hpa.yaml) scales the gateway from `1` to `5`
  replicas on CPU (`70%`) and memory (`80%`); [`k8s/pdb.yaml`](k8s/pdb.yaml)
  maintains `minAvailable: 1`.
- [`k8s/secrets.yaml`](k8s/secrets.yaml) intentionally ships empty (`data: {}`);
  inject `HF_TOKEN` via your cluster's secret manager for gated models.
- [`k8s/keda-vllm-scaler.yaml`](k8s/keda-vllm-scaler.yaml) is an optional KEDA
  reference scaling vLLM (`1` to `3` replicas) on `sum(vllm:num_requests_waiting) > 5`;
  each vLLM replica requests `nvidia.com/gpu: "1"`, so horizontal engine scaling
  requires a multi-GPU cluster.

---

## Design trade-offs & production hardening roadmap

These boundaries are explicit in the current implementation:

1. **Process-local admission & circuit-breaker state:**
   `SlidingWindowRateLimiter` is shared across gateway replicas via Redis, whereas
   `AdmissionController` and `CircuitBreaker` use per-process `asyncio.Lock` state.
   When scaling the gateway to `N` replicas via HPA, the effective cluster-wide
   in-flight limit becomes `N * MAX_IN_FLIGHT_REQUESTS` unless coordinated or
   budgeted per replica.
2. **Rate-limiter identity & Lua scaling:**
   `X-API-Key` currently acts as a rate-limit bucket key without cryptographic API
   key authentication, and the client IP fallback reads `request.client.host`
   directly (behind an Ingress/LoadBalancer, trusted `X-Forwarded-For` handling is
   needed so users do not share one proxy IP bucket). Additionally, the Redis Lua
   script scans active token-window entries (`ZRANGE ... 0 -1`) per call (`O(N)` in
   window event count); replacing it with fixed sub-window hash buckets makes checks
   `O(1)` at very high RPS.
3. **Graceful SSE stream draining on shutdown:**
   `k8s/gateway-deployment.yaml` uses `preStop: sleep 5` to cover Kubernetes
   Service endpoint propagation delay before `SIGTERM`. True zero-drop rolling
   restarts for long-running SSE streams additionally require separating readiness
   from liveness and awaiting active stream completion inside FastAPI's shutdown hook.
4. **Single-pass payload inspection:**
   `model_proxy` parses the JSON request body for token estimation while
   `proxy_request` reads `request.body()` and checks `stream` when upstream headers
   are absent; forwarding the parsed metadata avoids duplicate JSON parsing on
   large base64 multimodal payloads.

---

## Development & verification scope

Run the full local static and unit-test suite matching [`.github/workflows/ci.yml`](.github/workflows/ci.yml):

```sh
pip install -r gateway/requirements-dev.txt -r benchmarks/requirements.txt
ruff check gateway baseline benchmarks monitoring/gpu scripts
mypy gateway/app scripts/plot_benchmark.py
PYTHONPATH=gateway:baseline:monitoring/gpu:. pytest gateway/tests baseline/tests monitoring/gpu/test_nvidia_smi_exporter.py benchmarks/test_plot_benchmark.py
```

- **Live GPU verification:** Compose stack (`vllm` + `baseline`), Locust sweeps,
  and `vllm bench serve` stress tests executed on an 8 GB RTX 5070 Laptop GPU.
- **Automated unit/integration tests (`pytest`):** Gateway proxy, SSE client
  disconnect cancellation, rate limiter, admission controller, circuit breaker,
  JSON observability, multimodal normalization, `nvidia-smi` exporter parsing, and
  benchmark plotting using `FakeRedis` and `httpx.MockTransport`.
- **Static infrastructure validation (CI):** Docker image builds (`gateway`,
  `baseline`), `docker compose config -q` across all overrides, and strict
  Kubernetes manifest schema validation via `kubeconform` (live cluster execution
  has not been run locally).
