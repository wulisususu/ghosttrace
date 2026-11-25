# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""MCP tool-call replay (spec ``mcp-config-repair``, requirements 2 and 3.2)."""

from __future__ import annotations

import base64
import json
from typing import Any

import httpx
import pytest

from ghosttrace.reproduction.service import classify, matches
from ghosttrace.runner.protocol import (
    FailureSignature,
    HttpRequestSpec,
    McpToolCallSpec,
    ReproductionManifest,
    RunOutcome,
)

SHA = "a" * 40


def manifest(input_: dict[str, Any]) -> ReproductionManifest:
    return ReproductionManifest.model_validate({"target_id": "t", "source_commit": SHA, "input": input_,
                                                "expected_failure": {"route": "mcp:track_shipping"}})


# ------------------------------------------------------------------ protocol
def test_manifest_input_is_http_or_tool_call_never_ambiguous() -> None:
    http = manifest({"method": "GET", "path": "/orders/1", "identity_ref": "seed:demo-ada"})
    tool = manifest({"kind": "mcp_tool", "tool": "track_shipping", "arguments": {"order_id": 1}, "identity_ref": "seed:demo-ada"})
    assert isinstance(http.input, HttpRequestSpec) and isinstance(tool.input, McpToolCallSpec)
    assert tool.input.route == "mcp:track_shipping"
    # A stored HTTP manifest (no "kind") still validates as HTTP after a JSON round trip.
    assert isinstance(ReproductionManifest.model_validate_json(http.model_dump_json()).input, HttpRequestSpec)
    assert isinstance(ReproductionManifest.model_validate_json(tool.model_dump_json()).input, McpToolCallSpec)


@pytest.mark.parametrize("arguments", [
    {"Order": 1},                      # argument names are lower-case identifiers
    {"order_id": {"nested": 1}},       # scalars only
    {"note": "x" * 501},               # short strings only
    {f"k{i}": "y" * 400 for i in range(12)},  # bounded total size
])
def test_tool_arguments_are_small_flat_scalars(arguments: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        McpToolCallSpec(tool="track_shipping", arguments=arguments, identity_ref="seed:demo-ada")


def test_tool_names_are_identifiers() -> None:
    with pytest.raises(ValueError):
        McpToolCallSpec(tool="track shipping; rm", identity_ref="seed:demo-ada")


# ------------------------------------------------------------------ signature matching
SIG = FailureSignature(route="mcp:track_shipping", exception_type="connection_refused")


def run(i: int, **kw: Any) -> RunOutcome:
    base: dict[str, Any] = {"run_index": i, "route": "mcp:track_shipping", "exception_type": "connection_refused",
                            "duration_ms": 1}
    base.update(kw)
    return RunOutcome(**base)


def test_tool_signature_needs_route_and_error_class() -> None:
    assert matches(run(0), SIG)
    assert not matches(run(0, exception_type="timeout"), SIG)
    assert not matches(run(0, exception_type=None), SIG)            # the call succeeded
    assert not matches(run(0, route="mcp:get_order"), SIG)
    assert classify([run(i) for i in range(3)], SIG, 3) == "reproduced"
    assert classify([run(0), run(1), run(2, exception_type=None)], SIG, 3) == "flaky"


# ------------------------------------------------------------------ catalogue arguments
def test_tool_arguments_only_come_from_a_matching_catalogue_entry(monkeypatch: pytest.MonkeyPatch) -> None:
    from ghosttrace.reproduction import manifest as m
    from ghosttrace.reproduction.scenarios import FaultScenario

    def scenario(request: dict[str, Any]) -> FaultScenario:
        return FaultScenario(id="GT-F099", title="t", service="order-mcp", kind="config_patch", ttl_seconds=60,
                             request=request, tests={}, restore={})

    monkeypatch.setattr(m, "load_scenarios", lambda: {
        "GT-F099": scenario({"method": "GET", "path": "/x", "tool_call": {"name": "track_shipping", "arguments": {"order_id": 7}}}),
        "GT-F098": scenario({"method": "GET", "path": "/x"})})
    assert m.replay_tool_arguments("GT-F099", "track_shipping") == {"order_id": 7}
    assert m.replay_tool_arguments("GT-F099", "get_order") is None   # another tool
    assert m.replay_tool_arguments("GT-F098", "track_shipping") is None
    assert m.replay_tool_arguments(None, "track_shipping") is None


def test_the_real_catalogue_declares_the_gt_f002_tool_call() -> None:
    from ghosttrace.reproduction.manifest import replay_tool_arguments

    assert replay_tool_arguments("GT-F002", "track_shipping") == {"order_id": 1001}


# ------------------------------------------------------------------ probe (target client)
def test_probe_arguments_are_base64_json_and_carry_the_identity() -> None:
    from support_target.client import mcp_probe

    encoded = base64.b64encode(json.dumps({"order_id": 1001}).encode()).decode()
    assert mcp_probe.parse_args(["track_shipping", "demo-ada", "--args-b64", encoded]) == (
        "track_shipping", "demo-ada", {"order_id": 1001, "customer_key": "demo-ada"})
    for bad in (["track_shipping", "demo-ada"], ["t", "i", "--json", encoded],
                ["t", "i", "--args-b64", base64.b64encode(b"[1]").decode()]):
        with pytest.raises(SystemExit):
            mcp_probe.parse_args(bad)


def _server(client_factory: Any = None) -> Any:
    from support_target.config import TargetSettings
    from support_target.order_mcp.server import build_server

    settings = TargetSettings(order_api_url="http://127.0.0.1:1", service_token="test-service-token-0123456789")
    return build_server(settings, client_factory=client_factory) if client_factory else build_server(settings)


async def test_probe_reports_a_real_connection_refusal_through_mcp() -> None:
    from support_target.client import mcp_probe

    out = await mcp_probe.call(_server(), "track_shipping", {"order_id": 1001, "customer_key": "demo-ada"})
    assert out == {"route": "mcp:track_shipping", "ok": False, "error_class": "connection_refused"}


async def test_probe_reports_success_without_printing_tool_output() -> None:
    from support_target.client import mcp_probe

    def ok() -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(
            200, json={"order_id": 1001, "status": "in_transit", "secret_note": "never printed"})),
            base_url="http://order-api.test")

    out = await mcp_probe.call(_server(ok), "track_shipping", {"order_id": 1001, "customer_key": "demo-ada"})
    assert out == {"route": "mcp:track_shipping", "ok": True, "error_class": None}


async def test_probe_reports_an_unreachable_mcp_server() -> None:
    from support_target.client import mcp_probe

    out = await mcp_probe.call("http://127.0.0.1:1/mcp", "track_shipping", {"order_id": 1})
    assert out["ok"] is False and out["error_class"] == "mcp_unavailable"
