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

Prometheus scrapes Gateway and vLLM; Grafana provisions a dashboard from it.
```

The gateway forwards `/v1/*`, streams Server-Sent Events without buffering the
full response, and closes the upstream stream when the downstream connection
ends. Redis errors fail closed with HTTP 503; exceeded limits return HTTP 429.
The in-process circuit breaker rejects calls with HTTP 503 while the upstream
is unhealthy and permits one recovery probe after its cooldown.

## Quick start

Requirements: Docker Compose v2, an NVIDIA GPU with the NVIDIA Container
Toolkit, and enough VRAM for the selected model.

1. Copy `.env.example` to `.env`.
2. Keep the `local-8gb` defaults for a small local model, or set a 24 GB
   profile as described below.
3. Start the stack:

   ```sh
   docker compose up --build
   ```

4. Check `http://localhost:8080/health`, Prometheus at
   `http://localhost:9090`, and Grafana at `http://localhost:3000`.
5. Send an OpenAI-compatible request:

   ```sh
   curl.exe http://localhost:8080/v1/chat/completions \
     -H "Content-Type: application/json" \
     -d '{"model":"Qwen/Qwen2.5-1.5B-Instruct","messages":[{"role":"user","content":"Hello"}],"stream":true}'
   ```

The first start downloads model weights. Set `MODEL_ID` to a model available
from Hugging Face or from a mounted local cache. The GPU-enabled Compose
configuration is not expected to start on a machine without NVIDIA GPU
support.

### VRAM profiles

| Profile | Suggested model | GPU memory utilization | Max context | Notes |
| --- | --- | ---: | ---: | --- |
| `local-8gb` | `Qwen/Qwen2.5-1.5B-Instruct` | `0.88` | `4096` | Default `.env.example`; model size and context affect actual VRAM use. |
| `cloud-24gb` | `Qwen/Qwen2.5-7B-Instruct` | `0.90` | `8192` | In `.env`, change `MODEL_ID`, `GPU_MEMORY_UTILIZATION`, and `MAX_MODEL_LEN`. |

These are starting configurations, not hardware guarantees. Quantization,
batching, context length, and GPU overhead change the usable memory.

## Baseline A/B run

Run the naive Transformers server and gateway instead of vLLM:

```sh
docker compose -f docker-compose.baseline.yml up --build
```

The baseline loads the same `MODEL_ID` and serves `/v1/chat/completions`.
Use an identical model, prompt, token limit, GPU, and concurrency sweep when
comparing it with vLLM. Run the gateway benchmark against each stack in turn:

```sh
pip install -r benchmarks/requirements.txt
# Run the sweep script from WSL or Git Bash.
# With the vLLM stack available at localhost:8080:
TARGET_URL=http://localhost:8080 OUTPUT_DIR=results/vllm bash benchmarks/run_sweep.sh
# With the baseline stack available at localhost:8080:
TARGET_URL=http://localhost:8080 OUTPUT_DIR=results/baseline bash benchmarks/run_sweep.sh
python benchmarks/plot_results.py \
  --baseline results/baseline \
  --vllm results/vllm \
  --output docs/images/benchmark-comparison.png
```

The sweep stages are 1, 5, 10, 25, 50, 75, and 100 concurrent users; each stage
defaults to 30 seconds and can be changed with `DURATION`. Locust reports custom
TTFT (first non-empty content event) and ITL (between content events) samples.
Performance depends on the model, hardware, and workload.

### Benchmark results

No measurements are published yet. Populate this table from a recorded run;
do not compare results unless the model, hardware, token limits, and prompt are
the same.

| Engine | Model / GPU | Concurrent users | p95 TTFT | Mean ITL | Throughput |
| --- | --- | ---: | ---: | ---: | ---: |
| Transformers baseline | Not measured | n/a | n/a | n/a | n/a |
| vLLM | Not measured | n/a | n/a | n/a | n/a |

### Demo

Video demo: link not yet supplied. Dashboard provisioning files are in
[`monitoring/grafana/provisioning`](monitoring/grafana/provisioning/); generated
screenshots and benchmark charts belong in [`docs/images`](docs/images/).

## Kubernetes

The manifests in `k8s/` target a cluster with an NVIDIA device plugin. Apply
them with:

```sh
kubectl apply -f k8s/namespace.yaml
kubectl apply -f k8s/configmap.yaml
kubectl apply -f k8s/redis.yaml
kubectl apply -f k8s/vllm-deployment.yaml
kubectl apply -f k8s/gateway-deployment.yaml
kubectl apply -f k8s/gateway-hpa.yaml
```

Build and publish the gateway image as `omniserve-gateway:latest` (or update
the deployment image) before applying it. The gateway HPA requires the
Kubernetes Metrics Server. `k8s/keda-vllm-scaler.yaml` is an optional reference:
install KEDA and provide a reachable Prometheus service before applying it.
Scaling vLLM also requires enough GPU capacity and should be load-tested.

## Configuration and monitoring

Gateway settings are environment variables declared in
[`gateway/app/config.py`](gateway/app/config.py). Prometheus scrapes the gateway
and vLLM; alert rules cover KV-cache utilization, gateway time-to-first-token,
and the vLLM waiting queue. Grafana auto-loads the provisioned datasource and
dashboard.

The rate limiter is a Redis-atomic sliding window keyed by client IP. The
circuit breaker is process-local; for multiple gateway replicas each instance
maintains its own breaker state.

## Development

```sh
pip install -r gateway/requirements-dev.txt
PYTHONPATH=gateway pytest gateway/tests
ruff check gateway baseline benchmarks
```

CI runs Ruff, gateway tests, Docker image builds, Compose configuration checks,
and Kubernetes manifest validation.
