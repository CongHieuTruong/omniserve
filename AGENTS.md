# Agent instructions

## Architecture

- `gateway/app/main.py` owns FastAPI lifespan, health/metrics routes, and request admission.
- `gateway/app/proxy.py` forwards HTTP and SSE traffic; `circuit_breaker.py`, `rate_limiter.py`, and `admission.py` implement resilience controls.
- `gateway/app/config.py` defines environment-backed settings; `request_logging.py` handles request IDs and telemetry.
- `baseline/server.py` and `baseline/multimodal.py` implement the Transformers comparison server.
- `k8s/` contains Kubernetes manifests; `monitoring/` contains Prometheus, Grafana, and GPU exporter configuration.
- `benchmarks/` and `scripts/` contain load/plot tooling; benchmarks require a running engine and are not CPU unit tests.

## Development and verification

- Install CPU development dependencies: `pip install -r gateway/requirements-dev.txt -r benchmarks/requirements.txt`
- Run the shared CPU-safe verification gate: `python scripts/verify.py`
- Without benchmark dependencies, the gate reports that it skipped only the Locust import smoke; GPU/load runs stay separate.
- Run the focused gateway tests: `PYTHONPATH=gateway pytest gateway/tests`
- Run a GPU/Locust sweep only with an available GPU and running stack: `TARGET_URL=http://localhost:8080 ENGINE=vllm PROMETHEUS_URL=http://localhost:9090 OUTPUT_DIR=results/vllm bash benchmarks/run_sweep.sh`
- The Python gate is cross-platform. The sweep command uses Bash/POSIX environment assignments; on Windows use Git Bash or WSL, or set the variables in PowerShell before invoking Bash.
- CI separately builds `gateway` and `baseline`, validates Compose configurations, and runs strict `kubeconform` against `k8s/`.

## Core invariants

- Keep async request paths non-blocking; use async clients and explicit, bounded timeouts for network I/O.
- Preserve structured HTTP errors and exception causes. Do not swallow exceptions or convert failed upstream operations into success-shaped responses.
- Close upstream responses and release admission slots on completion, disconnect, cancellation, and error. Keep SSE streams unbuffered and drain them deliberately during shutdown.
- Every circuit-breaker path must record success/failure or release a half-open probe; do not bypass the breaker on gateway proxy requests.
- Mutations and retryable operations need explicit idempotency semantics; do not add automatic retries to non-idempotent requests.
- Keep CPU tests deterministic and separate from GPU/Locust benchmarks. Tests should exercise the behavior under test rather than mock it away.
- Keep Kubernetes startup, readiness, and liveness semantics distinct; preserve graceful termination, resource requests/limits, and secret references.

## Tool adapters

- GitHub Copilot-specific instructions, prompts, hooks, and reviewer profile live in `.github/`.
- Antigravity rules, skills, and workflows live in `.agents/`.
- Both adapters use `python scripts/verify.py` as the shared verification entry point.
