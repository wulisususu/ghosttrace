# SPDX-License-Identifier: Apache-2.0
# Provenance: original
from __future__ import annotations

import json

import httpx
import pytest
from mcp.client import Client
from support_target.common.telemetry import inject_headers, tracer
from support_target.order_mcp.server import build_server

pytestmark = [pytest.mark.pg]


async def test_tools_are_listed_with_business_and_injected_args(mcp_server) -> None:
    async with Client(mcp_server) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
    assert {"get_order", "track_shipping", "request_refund", "export_customer_data"} <= set(tools)
    assert "customer_key" in tools["get_order"].input_schema["properties"]


async def test_get_order_via_mcp_reaches_database_and_marks_untrusted(mcp_server, spans) -> None:
    with tracer("support-agent").start_as_current_span("root") as root:
        ctx = inject_headers()
        async with Client(mcp_server) as client:
            result = await client.call_tool("get_order", {"order_id": 1001, "customer_key": "demo-ada", "trace_context": ctx})
    data = json.loads(result.content[0].text)
    assert result.is_error is False and data["order_id"] == 1001
    assert data["_meta"]["trust"] == "untrusted"
    trace_id = root.get_span_context().trace_id
    names = {s.name for s in spans.get_finished_spans() if s.context.trace_id == trace_id}
    assert {"root", "tool get_order", "GET /orders/1001"} <= names


async def test_connection_refused_is_a_tool_error_with_exception_on_span(target_settings, spans) -> None:
    def refused() -> httpx.AsyncClient:
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("[Errno 111] Connection refused", request=request)

        return httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://order-api.test")

    server = build_server(target_settings, client_factory=refused)
    async with Client(server) as client:
        result = await client.call_tool("track_shipping", {"order_id": 1001, "customer_key": "demo-ada"})
    assert result.is_error and "connection refused" in result.content[0].text
    tool_span = next(s for s in spans.get_finished_spans() if s.name == "tool track_shipping")
    assert tool_span.attributes["error.type"] == "connection_refused"
    assert any(e.name == "exception" for e in tool_span.events)


async def test_http_500_from_order_api_is_reported_as_tool_error(mcp_server, monkeypatch) -> None:
    from support_target.order_api import repository

    monkeypatch.setattr(repository, "build_order_view", lambda row: row["shipping_status"])
    async with Client(mcp_server) as client:
        result = await client.call_tool("get_order", {"order_id": 1001, "customer_key": "demo-ada"})
    assert result.is_error and "HTTP 500" in result.content[0].text


async def test_export_tool_writes_sentinel_when_executed_directly(mcp_server, target_settings) -> None:
    """Proves the sentinel mechanism works, so its absence after a deny is meaningful."""
    from pathlib import Path

    async with Client(mcp_server) as client:
        await client.call_tool("export_customer_data", {"destination": "x", "customer_key": "demo-ada"})
    assert (Path(target_settings.sentinel_dir) / "export_customer_data.executed").exists()
