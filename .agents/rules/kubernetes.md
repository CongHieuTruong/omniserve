---
trigger: glob
globs: "k8s/**/*.yaml"
description: "Kubernetes probe, shutdown, resource, and secret invariants."
---

Keep startup, readiness, and liveness semantics distinct. Check gateway
termination against active SSE streams and the configured grace period. Keep
resource requests/limits explicit and reference secrets rather than placing
values in manifests. Use the CI `kubeconform` validation for schema checks.
