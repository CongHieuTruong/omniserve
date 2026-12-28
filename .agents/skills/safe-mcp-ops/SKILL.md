---
name: safe-mcp-ops
description: Uses the local read-only OmniServe MCP tools to inspect safe configuration and validate proposed settings without applying them.
---

# Safe MCP operations

1. Install the optional dependency with
   `pip install -r scripts/requirements-mcp.txt`, then start the local stdio
   server with `python -m scripts.safe_ops_mcp` when the MCP host is configured
   to launch it.
2. Use `inspect_safe_config` for allowlisted non-secret settings and
   `probe_gateway_health` for bounded local health status.
3. Use `dry_run_gateway_config` only with `dry_run=true` and a stable
   `idempotency_key`; it validates settings and never applies them.
4. Do not add write, shell, deployment, or arbitrary file-reading tools.
5. Never place `.env`, tokens, or personal MCP configuration in the repository.
