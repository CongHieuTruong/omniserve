import asyncio
from typing import Any

import pytest
from mcp.server.fastmcp.exceptions import ToolError

from scripts.safe_ops_mcp import mcp


def _structured_result(result: Any) -> dict[str, Any]:
    assert isinstance(result, tuple)
    return result[1]


def test_safe_ops_tools_are_scoped_and_configuration_is_redacted() -> None:
    async def scenario() -> None:
        tools = await mcp.list_tools()
        names = {tool.name for tool in tools}
        assert names == {
            "inspect_safe_config",
            "probe_gateway_health",
            "dry_run_gateway_config",
        }

        result = _structured_result(await mcp.call_tool("inspect_safe_config", {}))
        assert "rate_limit_requests" in result["config"]
        assert "upstream_url" not in result["config"]
        assert "redis_url" not in result["config"]

    asyncio.run(scenario())


def test_dry_run_is_idempotent_and_never_applies_changes() -> None:
    async def scenario() -> None:
        arguments = {
            "changes": {"rate_limit_requests": 80},
            "idempotency_key": "safe-ops-test-unique",
        }
        first = _structured_result(
            await mcp.call_tool("dry_run_gateway_config", arguments)
        )
        repeated = _structured_result(
            await mcp.call_tool("dry_run_gateway_config", arguments)
        )

        assert first["applied"] is False
        assert first == repeated
        assert first["candidate"]["rate_limit_requests"] == 80

        with pytest.raises(ToolError):
            await mcp.call_tool(
                "dry_run_gateway_config",
                {
                    "changes": {"rate_limit_requests": 81},
                    "idempotency_key": "safe-ops-test-unique",
                },
            )

        with pytest.raises(ToolError):
            await mcp.call_tool(
                "dry_run_gateway_config",
                {
                    "changes": {"rate_limit_requests": 80},
                    "idempotency_key": "safe-ops-no-apply",
                    "dry_run": False,
                },
            )

    asyncio.run(scenario())
