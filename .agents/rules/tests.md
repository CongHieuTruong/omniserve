---
trigger: glob
globs: "**/test_*.py"
description: "Test behavior at the real boundary and cover relevant failure paths."
---

Do not mock away the behavior under test. Exercise stream iteration and cleanup,
validation, and timeout/error paths. `FakeRedis` and `httpx.MockTransport` are
appropriate for caller unit tests, not proof that Redis Lua or a live server
behaves correctly. Keep GPU and Locust load runs outside CPU unit tests.
