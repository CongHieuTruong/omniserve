---
name: add-gateway-endpoint
description: Adds or updates a FastAPI route in gateway/app with focused tests, error handling, and verification.
---

# Add a gateway endpoint

1. Read `AGENTS.md`, `gateway/app/main.py`, and the modules used by the route.
2. State the request contract, dependencies, timeout, and failure responses
   before editing.
3. Keep async I/O non-blocking and route requests through existing rate-limit,
   admission, breaker, logging, and proxy boundaries where applicable.
4. Add focused tests in `gateway/tests/` for normal, rejected, timeout, and
   cleanup behavior relevant to the change.
5. Run `python scripts/verify.py`; report exact output and any checks not run.
