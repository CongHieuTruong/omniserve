---
applyTo: "k8s/**"
---

Keep startup, readiness, and liveness probes aligned with their distinct
failure semantics. Review gateway termination against active SSE streams,
`preStop`, and `terminationGracePeriodSeconds`. Preserve CPU/memory/GPU
requests and limits, use secret references rather than plaintext values, and
validate manifests through the existing CI `kubeconform` job. Run
`python scripts/verify.py` for the shared CPU-safe gate.
