import asyncio

import httpx
from app.main import app


def test_gateway_metrics_endpoint_exposes_required_custom_metrics() -> None:
    async def scenario() -> None:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            await client.get("/metrics")
            response = await client.get("/metrics")

        assert response.status_code == 200
        assert "gateway_requests_total" in response.text
        assert "gateway_active_streams" in response.text
        assert "gateway_overhead_seconds_bucket" in response.text
        assert 'gateway_requests_total{status="200"}' in response.text

    asyncio.run(scenario())
