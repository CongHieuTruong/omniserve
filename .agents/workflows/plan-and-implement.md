---
description: Plan a bounded OmniServe change before editing, then implement and verify it.
---

1. Read `AGENTS.md` and the directly involved modules/tests.
2. Write a reviewable plan artifact with scope, non-goals, failure modes, files,
   and verification commands. Ask for clarification if behavior or scope is
   ambiguous.
3. Split only independent work into separate Agent Manager tasks or
   `git worktree` branches; do not let parallel tasks edit the same files.
4. Implement the smallest coherent change and add focused tests.
5. Run `python scripts/verify.py`; record the exact outcome in the walkthrough
   artifact. Keep GPU/Locust benchmarks separate.
