# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""The MCP server keeps DNS-rebinding protection but admits its configured address.

Found on the first real-model lab run: the SDK's loopback-only default made the
server answer ``Host: order-mcp:8102`` with 421, so the agent never reached a tool.
"""

from __future__ import annotations

from starlette.testclient import TestClient
from support_target.config import TargetSettings
from support_target.order_mcp.server import build_server, transport_security

INIT = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}},
}
HEADERS = {"accept": "application/json, text/event-stream", "content-type": "application/json"}


def _settings(**overrides: str) -> TargetSettings:
    return TargetSettings(mcp_url="http://order-mcp:8102/mcp", otlp_endpoint="", **overrides)


def test_allow_list_covers_mcp_url_loopback_and_extras() -> None:
    sec = transport_security(_settings(mcp_allowed_hosts=" mcp.lab:9000 ,"))
    assert sec.enable_dns_rebinding_protection is True
    assert sec.allowed_hosts == ["127.0.0.1:*", "localhost:*", "[::1]:*", "order-mcp:8102", "mcp.lab:9000"]


def test_default_port_url_allows_bare_hostname() -> None:
    sec = transport_security(TargetSettings(mcp_url="http://order-mcp/mcp"))
    assert "order-mcp" in sec.allowed_hosts


def _post(host: str) -> int:
    settings = _settings()
    app = build_server(settings).streamable_http_app(transport_security=transport_security(settings))
    with TestClient(app, base_url=f"http://{host}") as client:
        return client.post("/mcp", json=INIT, headers=HEADERS).status_code


def test_configured_host_is_accepted() -> None:
    assert _post("order-mcp:8102") == 200


def test_foreign_host_is_rejected() -> None:
    assert _post("evil.example:8102") == 421
