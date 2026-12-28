---
description: Perform a read-only production review and run the shared verification gate before a PR.
---

1. Read the current diff and relevant callers/tests; do not edit during review.
2. Apply the checklist in `.github/agents/pr-reviewer.agent.md`, including
   async blocking I/O, timeouts/cancellation, SSE cleanup, breaker paths,
   idempotency, test realism, secrets, and Kubernetes probes/drain.
3. Rank evidence-backed findings as `Blocker`, `Major`, or `Minor`, with
   `file:line`, failure mode, and the smallest fix.
4. Run `python scripts/verify.py` and include its exact output.
5. Require human review of the diff, verification output, and rollback plan.
