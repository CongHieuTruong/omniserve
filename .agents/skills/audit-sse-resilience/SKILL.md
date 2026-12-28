---
name: audit-sse-resilience
description: Audits SSE lifecycle, disconnect cleanup, cancellation, timeouts, and shutdown in the gateway.
---

# Audit SSE resilience

1. Trace `gateway/app/main.py` to `gateway/app/proxy.py`, then inspect
   `gateway/app/admission.py` and `gateway/app/circuit_breaker.py`.
2. Check upstream response close, admission release, active-stream metric,
   cancellation, timeout, read failure, and disconnect paths.
3. Compare shutdown behavior with `k8s/gateway-deployment.yaml`; distinguish
   readiness from liveness and check the termination grace window.
4. Inspect `gateway/tests/test_proxy.py` for behavior that is exercised versus
   mocked away.
5. Report evidence-backed findings with `file:line`, failure mode, and smallest
   fix. Do not edit during an audit.
