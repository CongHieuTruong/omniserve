---
mode: agent
description: Audit gateway SSE cancellation, cleanup, and shutdown behavior.
---

Trace one streamed request through `gateway/app/main.py`,
`gateway/app/proxy.py`, `gateway/app/admission.py`, and
`gateway/app/circuit_breaker.py`. Check disconnect, cancellation, upstream
timeout/error, response close, active-stream metrics, and Kubernetes
termination in `k8s/gateway-deployment.yaml`. Report only evidence-backed
findings with file/line, failure mode, and smallest fix. Do not edit files.
Run `python scripts/verify.py` only when asked to validate changes.
