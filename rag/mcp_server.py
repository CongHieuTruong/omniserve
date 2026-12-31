import os

import httpx
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("omniserve-rag")
_API_URL = os.getenv("RAG_API_URL", "http://127.0.0.1:8090").rstrip("/")


@mcp.tool()
async def search_documents(query: str, limit: int = 5) -> dict[str, object]:
    """Search OmniServe's pgvector and PostgreSQL full-text index."""
    if not query.strip() or len(query) > 2000:
        raise ValueError("query must contain 1-2000 characters")
    if not 1 <= limit <= 10:
        raise ValueError("limit must be between 1 and 10")
    timeout = httpx.Timeout(5.0, connect=1.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.post(
            f"{_API_URL}/api/search",
            json={"query": query, "limit": limit},
        )
        response.raise_for_status()
    result = response.json()
    if not isinstance(result, dict):
        raise ValueError("RAG API returned an invalid search result")
    return result


if __name__ == "__main__":
    mcp.run()
