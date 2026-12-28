---
mode: agent
description: Add or update a FastAPI gateway route with focused tests and telemetry.
---

Inspect `AGENTS.md`, `gateway/app/main.py`, and the relevant gateway modules
before editing. State the route contract and failure modes first. Preserve
request IDs, rate limiting, admission control, circuit-breaker accounting,
timeouts, and structured errors where applicable. Add focused tests under
`gateway/tests/` for success, rejection, and upstream failure paths; do not mock
away the behavior being changed. Run `python scripts/verify.py` and summarize
the exact result.
