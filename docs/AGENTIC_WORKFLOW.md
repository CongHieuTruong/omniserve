[DEMO_VIDEO_LINK]

# Agentic engineering workflow

## One source, tool-specific adapters

```text
                         AGENTS.md
                 (architecture, invariants, commands)
                            |
             +--------------+---------------+
             |                              |
    Antigravity adapters               Copilot adapters
       .agents/                           .github/
 rules / skills / workflows      applyTo / read-only reviewer / hooks
 Agent Manager + Plan and         scoped prompts + PR template
 Walkthrough Artifacts
             |                              |
             +--------------+---------------+
                            |
                 python scripts/verify.py
                   shared CPU-safe gate
                            |
             GitHub Actions CI + local runs
```

`AGENTS.md` keeps only standing repository facts. Path-scoped instructions and
Antigravity rules load only where relevant; `SKILL.md` procedures are discovered
by name and loaded when a task matches. This reduces repeated context while
keeping the command and invariant source shared. Open formats make another
agent adapter (for example, Claude Code) a thin mapping to the same facts and
scripts, not a rewrite of the engineering rules.

The checked-in Copilot hooks use the CLI/cloud hook schema; VS Code hook support
is surface-specific and may require a different configuration. The path guard
blocks explicit sensitive-path tool inputs as a workflow safeguard, not as a
replacement for secret management or filesystem permissions.

## Parallel work and context discipline

Plan first: agree on scope, non-goals, failure modes, and verification before
editing, then preserve the plan and final walkthrough as reviewable artifacts.
Independent work can run in parallel through Antigravity Agent Manager or
separate `git worktree` branches; assign disjoint files and integrate only after
each branch passes the shared gate. In this session the optional safe-ops
server is isolated on `feat/mcp-safe-ops`, separate from the workflow setup on
`chore/agentic-workflow`; dependency setup and workflow work proceeded in
parallel in those linked worktrees. Keep each agent focused on one bounded
objective and return findings rather than large intermediate dumps. A human
review and the read-only reviewer checklist are required before merge.

## Real issues caught and prevented

The read-only production review covered `gateway/app/proxy.py`,
`gateway/app/main.py`, and `k8s/gateway-deployment.yaml`. It found and verified:

- `scripts/verify.py`: the first stop-hook output check found plotting-help
  diagnostics mixed into stdout ahead of the JSON decision. The shared runner
  now routes diagnostics to stderr, and a regression test protects the
  machine-readable hook response.
- Local hook verification exposed two environment edge cases: mypy's stale
  incremental cache raised an internal error, and a Python environment without
  the optional Locust dependency could not run the benchmark import smoke.
  The gate now runs mypy without its incremental cache and explicitly skips
  only that smoke when Locust is unavailable; CI installs benchmark
  requirements and continues to run it.
- `gateway/app/proxy.py:224-226`: a non-streaming upstream body read error records
  a breaker failure but re-raises raw `httpx.HTTPError`; a `MockTransport`
  reproduction confirmed an upstream `ReadError` after HTTP 200 headers becomes
  gateway HTTP 500. Follow-up: map the read failure to a structured 502 and test
  the response and breaker accounting.
- `gateway/app/main.py:55-66` with `k8s/gateway-deployment.yaml:33-43`: the same
  dependency-checking `/health` route is used for readiness and liveness, so a
  Redis/model outage can trigger gateway restarts. Separate process liveness
  from dependency readiness.
- The existing README hardening roadmap already records that the gateway's
  `preStop: sleep 5` and 30-second termination grace do not guarantee draining
  long-running SSE streams.

No inference, benchmark, or production gateway behavior was changed here. The
smallest recommended follow-up is `fix/proxy-read-error-status`; the real
fix/commit diff belongs here after that follow-up PR is implemented:

`[TBD after Phase 3 PR]`
