---
applyTo: "**/test_*.py"
---

Test observable behavior and failure paths in the real boundary under test.
Do not mock away stream iteration, cancellation/cleanup, Redis script behavior,
or validation being asserted. Use existing `httpx.MockTransport` and `FakeRedis`
patterns only when the assertion is specifically about the caller; prefer an
integration test when it must prove Redis or network behavior. Cover timeout,
error, and retry/idempotency semantics where applicable. Run
`python scripts/verify.py`.
