---
name: safe-verification-bench
description: Runs OmniServe CPU-safe checks separately from GPU and Locust benchmarks.
---

# Safe verification and benchmark separation

1. For ordinary code changes, run `python scripts/verify.py`. It runs the
   shared lint, type, CPU-test, and smoke checks.
2. Do not start Docker, download model weights, allocate a GPU, or run Locust
   for a unit-test change.
3. Run `benchmarks/run_sweep.sh` only when a GPU-backed model stack is already
   available; follow the engine-specific commands in `README.md`.
4. Report benchmark hardware, engine, workload, and exact command only when the
   benchmark was actually run.
