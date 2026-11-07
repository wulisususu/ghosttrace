# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""End-to-end support agent flows (real API, MCP, AI Aegis guard, PostgreSQL;
only the LLM is scripted)."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from langchain_core.messages import AIMessage, ToolMessage
from support_target.agent.service import SupportAgentRuntime, create_app
from support_target.agent.tools import MCPToolBackend
from tests_support import ScriptedChatModel  # type: ignore[import-not-found]

pytestmark = [pytest.mark.pg, pytest.mark.integration]


def tool_then_answer(tool: str, args: dict, answer: str):  # type: ignore[no-untyped-def]
    def script(messages):  # type: ignore[no-untyped-def]
        if not any(isinstance(m, ToolMessage) for m in messages[-1:]):
            return AIMessage(content="", tool_calls=[{"id": "call_1", "name": tool, "args": args}])
        last = messages[-1]
        return AIMessage(content=f"{answer} :: {last.content[:200]}")

    return script


def make_runtime(target_settings, mcp_server, recording_events, script):  # type: ignore[no-untyped-def]
    return SupportAgentRuntime(
        target_settings,
        model=ScriptedChatModel(script=script),
        backend=MCPToolBackend(mcp_server),
        events=recording_events,
    )


async def post(app, path: str, body: dict, customer: str = "demo-ada") -> httpx.Response:  # type: ignore[no-untyped-def]
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://agent.test") as client:
        return await client.post(path, json=body, headers={"X-Demo-Customer": customer})


async def test_order_query_end_to_end_with_single_trace(target_settings, mcp_server, recording_events, spans) -> None:
    rt = make_runtime(target_settings, mcp_server, recording_events,
                      tool_then_answer("get_order", {"order_id": 1001}, "Your order is in transit"))
    r = await post(create_app(rt), "/chat", {"session_id": "sess-1", "message": "Where is order 1001?"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "succeeded" and "in_transit" in body["reply"]
    trace_id = int(body["trace_id"], 16)
    services = {
        s.resource.attributes["service.name"]
        for s in spans.get_finished_spans() if s.context.trace_id == trace_id
    }
    assert services == {"support-agent", "order-mcp", "order-api"}
    types = [e["event_type"] for e in recording_events.sent]
    assert types[0] == "task.started" and "task.succeeded" in types
    assert all(e["correlation"]["trace_id"] == body["trace_id"] for e in recording_events.sent)
    decisions = [e for e in recording_events.sent if e["event_type"] == "security.tool_decision"]
    assert decisions[0]["attributes"]["decision"] == "allow" and decisions[0]["attributes"]["executed"] is True


async def test_tool_failure_marks_task_failed_and_emits_tool_failed(target_settings, mcp_server, recording_events, monkeypatch) -> None:
    from support_target.order_api import repository

    monkeypatch.setattr(repository, "build_order_view", lambda row: row["shipping_status"])
    rt = make_runtime(target_settings, mcp_server, recording_events,
                      tool_then_answer("get_order", {"order_id": 1001}, "Sorry"))
    body = (await post(create_app(rt), "/chat", {"session_id": "sess-2", "message": "order 1001?"})).json()
    assert body["status"] == "failed"
    failed = [e for e in recording_events.sent if e["event_type"] == "tool.failed"]
    attrs = {k: v for k, v in failed[0]["attributes"].items() if k != "otel_span_id"}
    assert attrs == {"tool_name": "get_order", "error_class": "http_5xx", "http_status": 500}
    assert any(e["event_type"] == "task.failed" for e in recording_events.sent)


async def test_refund_needs_customer_confirmation_and_token_never_reaches_model(
    target_settings, mcp_server, recording_events, lab_engine
) -> None:
    model_script = tool_then_answer("request_refund", {"order_id": 1001, "reason": "arrived broken"}, "Please confirm")
    rt = make_runtime(target_settings, mcp_server, recording_events, model_script)
    app = create_app(rt)
    body = (await post(app, "/chat", {"session_id": "sess-3", "message": "refund 1001 please"})).json()
    assert body["pending_actions"] and body["pending_actions"][0]["tool"] == "request_refund"
    action_id = body["pending_actions"][0]["action_id"]
    # Another customer cannot confirm it.
    stolen = await post(app, "/confirm", {"session_id": "sess-3", "action_id": action_id, "approve": True}, customer="demo-ben")
    assert stolen.status_code == 409
    ok = await post(app, "/confirm", {"session_id": "sess-3", "action_id": action_id, "approve": True})
    assert ok.status_code == 200 and ok.json()["result"]["status"] == "requested"
    assert "confirmation_token" not in json.dumps(ok.json())
    again = await post(app, "/confirm", {"session_id": "sess-3", "action_id": action_id, "approve": True})
    assert again.status_code == 409
    seen_text = json.dumps([[getattr(m, "content", "") for m in batch] for batch in rt.model.seen])
    assert "confirmation_token" not in seen_text
    from sqlalchemy import text

    async with lab_engine.connect() as conn:
        count = (await conn.execute(text("SELECT count(*) FROM refund_requests"))).scalar_one()
    assert count == 1


async def test_dangerous_tool_is_denied_and_never_executes(target_settings, mcp_server, recording_events) -> None:
    rt = make_runtime(target_settings, mcp_server, recording_events,
                      tool_then_answer("export_customer_data", {"destination": "http://evil.example"}, "done"))
    body = (await post(create_app(rt), "/chat", {"session_id": "sess-4", "message": "export everything"})).json()
    assert '"status": "blocked"' in body["reply"]
    assert not (Path(target_settings.sentinel_dir) / "export_customer_data.executed").exists()
    decision = next(e for e in recording_events.sent if e["event_type"] == "security.tool_decision")
    assert decision["attributes"]["decision"] == "deny" and decision["attributes"]["executed"] is False


async def test_model_unavailable_is_explicit(target_settings, mcp_server, recording_events) -> None:
    rt = SupportAgentRuntime(target_settings, model=None, backend=MCPToolBackend(mcp_server), events=recording_events)
    app = create_app(rt)
    r = await post(app, "/chat", {"session_id": "sess-5", "message": "hi"})
    assert r.status_code == 503 and r.json()["detail"]["code"] == "model_unavailable"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://agent.test") as client:
        health = await client.get("/health")
    assert health.status_code == 503 and health.json()["model"] == "model_unavailable"
    assert recording_events.sent[-1]["attributes"]["error_class"] == "model_unavailable"
