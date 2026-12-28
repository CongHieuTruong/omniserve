---
trigger: glob
globs: "gateway/app/**/*.py"
description: "Async gateway safety rules for proxying, resilience controls, and request lifecycle."
---

Use async I/O and explicit bounded timeouts in gateway request paths. Preserve
structured errors, circuit-breaker accounting, and admission-slot release.
Close upstream responses and release resources on SSE completion, disconnect,
cancellation, and error. Keep detailed review steps in
`.agents/skills/audit-sse-resilience/SKILL.md`.
