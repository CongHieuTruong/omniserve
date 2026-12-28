Read `AGENTS.md` first; it is the repository source of truth for architecture,
commands, and invariants. Keep these instructions as tool-specific pointers, not
a copy of the engineering rules.

- Use the path-scoped instructions in `.github/instructions/` when their files
  match the change.
- Before finishing, run `python scripts/verify.py` and report its result.
- Keep GPU and Locust benchmarks separate from the CPU-safe verification gate.
- Never read, add, or expose local `.env*`, credentials, or MCP configuration.
- Keep inference and benchmark behavior unchanged unless the task explicitly
  asks for it.
