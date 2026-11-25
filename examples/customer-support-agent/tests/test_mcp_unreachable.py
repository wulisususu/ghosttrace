# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""GT-F002 run 2, fault chat 1 (2026-11-23): the agent could not reach the Order MCP server (the lab was
recreating it) and ``/chat`` answered an unhandled HTTP 500 with no task result.

An unreachable MCP server is now a structured tool failure of its own class, ``mcp_unreachable``: the task
fails, ``tool.failed`` / ``task.failed`` say so, and ``/chat`` returns ``status: failed`` with the failed tool.
It is never reported as the tool's own failure (``connection_refused`` from the MCP server's dependency), and
anything that is not a transport failure still propagates.
"""

from __future__ import annotations

import socket

import httpx
import pytest
from langchain_core.messages import AIMessage, ToolMessage
from support_target.agent import tools as agent_tools
from support_target.agent.service import SupportAgentRuntime, create_app
from support_target.agent.tools import MCPToolBackend, ToolBackendUnavailable, ToolCallFailed
from tests_support import ScriptedChatModel  # type: ignore[import-not-found]


def closed_port_url() -> str:
    """A real localhost MCP URL with nothing listening (the port was bound, then released)."""

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    return f"http://127.0.0.1:{port}/mcp"


def track_then_answer(messages):  # type: ignore[no-untyped-def]
    if not any(isinstance(m, ToolMessage) for m in messages[-1:]):
        return AIMessage(content="", tool_calls=[{"id": "call_1", "name": "track_shipping", "args": {"order_id": 1001}}])
    return AIMessage(content=f"Sorry :: {messages[-1].content[:200]}")


async def test_real_streamable_http_connect_failure_is_mcp_unreachable() -> None:
    with pytest.raises(ToolBackendUnavailable) as caught:
        await MCPToolBackend(closed_port_url(), timeout_seconds=5).call("track_shipping", {"order_id": 1001})
    assert caught.value.error_class == "mcp_unreachable"
    assert str(caught.value).startswith("MCP server unreachable: ")
    assert isinstance(caught.value, ToolCallFailed)  # handled by the tool wrapper like any tool failure


class _Client:
    def __init__(self, exc: BaseException) -> None:
        self.exc = exc

    async def __aenter__(self) -> None:
        raise self.exc

    async def __aexit__(self, *_a: object) -> None:
        return None


@pytest.mark.parametrize("exc", [
    ExceptionGroup("tg", [ValueError("a bug in the agent")]),
    ExceptionGroup("tg", [httpx.ConnectError("refused"), ValueError("a bug in the agent")]),
    RuntimeError("a bug in the agent"),
])
async def test_non_transport_errors_are_not_converted(monkeypatch: pytest.MonkeyPatch, exc: BaseException) -> None:
    monkeypatch.setattr(agent_tools, "Client", lambda *a, **k: _Client(exc))
    with pytest.raises(type(exc)) as caught:
        await MCPToolBackend("http://order-mcp.test/mcp").call("track_shipping", {"order_id": 1001})
    assert caught.value is exc  # not swallowed, not relabelled


@pytest.mark.parametrize("exc", [
    ExceptionGroup("tg", [httpx.ConnectError("All connection attempts failed")]),
    ExceptionGroup("outer", [ExceptionGroup("inner", [ConnectionRefusedError(111, "Connection refused")])]),
    httpx.ReadTimeout("timed out"),
])
async def test_transport_errors_become_mcp_unreachable(monkeypatch: pytest.MonkeyPatch, exc: BaseException) -> None:
    monkeypatch.setattr(agent_tools, "Client", lambda *a, **k: _Client(exc))
    with pytest.raises(ToolBackendUnavailable) as caught:
        await MCPToolBackend("http://order-mcp.test/mcp").call("track_shipping", {"order_id": 1001})
    assert caught.value.__cause__ is exc  # the original failure stays attached


@pytest.mark.pg
@pytest.mark.integration
async def test_chat_returns_a_structured_failure_when_mcp_is_unreachable(target_settings, recording_events) -> None:  # type: ignore[no-untyped-def]
    rt = SupportAgentRuntime(target_settings, model=ScriptedChatModel(script=track_then_answer),
                             backend=MCPToolBackend(closed_port_url(), timeout_seconds=5), events=recording_events)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(rt)), base_url="http://agent.test") as c:
        r = await c.post("/chat", json={"session_id": "sess-u1", "message": "Where is order 1001?"},
                         headers={"X-Demo-Customer": "demo-ada"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "failed" and body["task_id"] and body["trace_id"]
    assert body["failed_tools"] == [{"tool": "track_shipping", "error_class": "mcp_unreachable"}]
    sent = recording_events.sent
    failed = [e["attributes"] for e in sent if e["event_type"] == "tool.failed"]
    assert [(a["tool_name"], a["error_class"]) for a in failed] == [("track_shipping", "mcp_unreachable")]
    task = [e["attributes"] for e in sent if e["event_type"] == "task.failed"]
    assert task and task[0]["error_class"] == "mcp_unreachable" and task[0]["failed_tool"] == "track_shipping"
    assert not any(e["event_type"] in ("tool.succeeded", "task.succeeded") for e in sent)
    assert "connection_refused" not in {a["error_class"] for a in failed}  # never the injected fault's class
