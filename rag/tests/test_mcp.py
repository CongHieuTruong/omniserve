import pytest
from mcp.server.fastmcp.exceptions import ToolError

from rag.mcp_server import mcp


@pytest.mark.asyncio
async def test_mcp_server_exposes_only_search_and_rejects_invalid_input():
    tools = await mcp.list_tools()
    assert {tool.name for tool in tools} == {"search_documents"}

    with pytest.raises(ToolError):
        await mcp.call_tool("search_documents", {"query": " "})
