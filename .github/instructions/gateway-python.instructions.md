---
applyTo: "gateway/app/**"
---

Follow the async gateway boundaries in `gateway/app/main.py` and
`gateway/app/proxy.py`. Use async I/O and explicit bounded timeouts. Preserve
request IDs, structured HTTP errors, circuit-breaker accounting, admission-slot
release, and upstream cleanup on SSE completion, disconnect, cancellation, and
failure. Add focused tests in `gateway/tests/` for relevant error and timeout
paths. Run `python scripts/verify.py`.
