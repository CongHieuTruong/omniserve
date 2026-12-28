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

## Workflow evidence

These screenshots document a plan, a verified review finding, and a CI status
snapshot. They are evidence of the displayed artifacts, not substitutes for
reviewing the current plan, source, or live pull-request checks.

### 1. Copilot plan before implementation

![Copilot plan artifact for separating gateway liveness from dependency readiness](./images/1.png)

The plan keeps `/health` as dependency readiness and proposes a dependency-free
`/live` route for startup and liveness probes, with focused tests and Kubernetes
manifest updates. This is a proposed plan, not proof that those changes were
implemented. The artifact also states that its requested read-only subagents
could not start because the runtime did not support the requested model. Do not
present this screenshot as evidence of parallel subagents actually running.

### 2. Copilot read-only production review

![Copilot pr-reviewer finding on the pre-fix proxy baseline](./images/2.png)

The `pr-reviewer` finding examines baseline commit `68bccc3` and identifies a
Major issue at `gateway/app/proxy.py:226`: after upstream response headers
arrive, a non-streaming body-read `httpx.HTTPError` is re-raised raw, producing
a gateway HTTP 500. The verified fix maps non-timeout body-read errors to a
structured HTTP 502 while preserving the exception cause, breaker accounting,
and response cleanup. See fix commit `7b744e2` and [PR #2](https://github.com/CongHieuTruong/omniserve/pull/2).

### 3. GitHub Actions status snapshot

![GitHub pull-request check summary showing four successful checks and no base conflicts](./images/3.png)

At capture time, the pull-request page showed four successful checks: Python
and validation jobs for both `pull_request` and `push`, with no base-branch
conflict reported. This image is a historical snapshot; check [PR #2](https://github.com/CongHieuTruong/omniserve/pull/2)
for its current checks and mergeability before relying on that status.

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
- `gateway/app/proxy.py`: a non-streaming upstream body read error recorded a
  breaker failure but re-raised raw `httpx.HTTPError`; a `MockTransport`
  reproduction confirmed an upstream `ReadError` after HTTP 200 headers became
  gateway HTTP 500. Fixed by mapping non-timeout body-read errors to structured
  HTTP 502 while preserving the exception cause and existing cleanup/breaker
  handling. Regression test:
  `gateway/tests/test_proxy.py::test_proxy_maps_upstream_body_read_error_to_502_and_closes_response`.
  The test reproduced HTTP 500 before the fix and now verifies HTTP 502,
  breaker-failure accounting, and upstream-response closure.
  Fix commit: `7b744e2`; PR: [#2](https://github.com/CongHieuTruong/omniserve/pull/2).
- `gateway/app/main.py:55-66` with `k8s/gateway-deployment.yaml:33-43`: the same
  dependency-checking `/health` route is used for readiness and liveness, so a
  Redis/model outage can trigger gateway restarts. Separate process liveness
  from dependency readiness.
- The existing README hardening roadmap already records that the gateway's
  `preStop: sleep 5` and 30-second termination grace do not guarantee draining
  long-running SSE streams.

The proxy fix was implemented on `fix/proxy-read-error-status` without changing
inference or benchmark behavior. Its focused regression and the full
CPU-verification gate pass; GPU and live load benchmarks were not run.
