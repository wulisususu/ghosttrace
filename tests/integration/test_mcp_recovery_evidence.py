# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Spec ``mcp-recovery-evidence``, server side, with the real support agent and Order MCP server.

GT-F002 run 1 (2026-11-23): the fault chats failed on two tools (``track_shipping`` and ``get_order``);
the lab acceptance replayed one, so one R11 alert never closed, and the support agent's R3 alerts could
not close at all (no tool success was reported). Here the same shape is produced through the target
harness and OTLP / task-event ingestion, then recovered tool by tool. The gate is not relaxed: the
incident resolves only after every failed tool has a linked success.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select

from ghosttrace.db.models import Alert, Event, Incident, Target
from ghosttrace.incidents.detection import (
    failed_operation,
    process_recoveries,
    sweep_incident_recovery,
)
from tests.conftest import AUTH
from tests.integration.test_incident_detection import push
from tests.support.target_harness import target_harness, tool_then_answer

pytestmark = [pytest.mark.pg, pytest.mark.integration]


@pytest.fixture(scope="session")
def lab_db(pg_server) -> str:  # type: ignore[no-untyped-def]
    return pg_server.create_database("gt_mcp_recovery_lab")


def refused_server(target):  # type: ignore[no-untyped-def]
    from support_target.order_mcp.server import build_server

    wrong = target.settings.model_copy(update={"order_api_url": "http://order-api:8199"})

    def refused() -> httpx.AsyncClient:
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("[Errno 111] Connection refused", request=request)
        return httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url=wrong.order_api_url)

    return build_server(wrong, client_factory=refused)


async def alerts_by_op(session) -> dict[tuple[str, tuple[str, str, str] | None], list[Alert]]:  # type: ignore[no-untyped-def]
    out: dict[tuple[str, tuple[str, str, str] | None], list[Alert]] = {}
    session.expire_all()  # the API changed them in its own sessions
    for a in (await session.execute(select(Alert).where(Alert.parent_alert_id.is_(None)))).scalars():
        out.setdefault((a.rule_id, await failed_operation(session, a)), []).append(a)
    return out


async def push_events_first(api, target) -> None:  # type: ignore[no-untyped-def]
    """The lab host's order: the agent's task events reach GhostTrace before the batched OTLP spans, so
    its ``tool.failed`` raises a primary R3 alert on the support agent (the alerts run 1 could not close)."""

    events = target.events.drain()
    if events:
        r = await api.post("/api/v1/events:batch", json={"schema_version": "1.0", "events": events}, headers=AUTH["ingest"])
        assert r.status_code == 202, r.text
    await push(api, target)


async def two_tool_incident(api, session, target):  # type: ignore[no-untyped-def]
    working = target.mcp
    target.mcp = refused_server(target)
    await target.chat(tool_then_answer("track_shipping", {"order_id": 1001}), "where is my parcel?")
    await target.chat(tool_then_answer("get_order", {"order_id": 1001}), "what did I order?", session="sess-h2")
    await push_events_first(api, target)
    await session.commit()
    target.mcp = working
    inc = (await api.get("/api/v1/incidents", headers=AUTH["viewer"])).json()["items"]
    incident = await session.get(Incident, uuid.UUID(next(i for i in inc if i["category"] == "dependency.connection_refused")["id"]))
    return incident


async def test_each_failed_tool_recovers_only_on_its_own_linked_success(api, session, lab_db, tmp_path, settings) -> None:
    async with target_harness(lab_db, tmp_path) as target:
        incident = await two_tool_incident(api, session, target)
        incident_id = incident.id
        ops = await alerts_by_op(session)
        r11 = {op[2] for (rule, op) in ops if rule == "R11" and op}
        r3_agent = {op[2] for (rule, op) in ops if rule == "R3" and op and op[0] == "support-agent"}
        assert r11 == {"track_shipping", "get_order"} and r3_agent == {"track_shipping", "get_order"}

        # Requirement 1.1: the acceptance spec names every failed tool, from the incident's alerts.
        from ghosttrace.approval.lab_apply import _recovery_spec

        await session.refresh(incident)
        spec = await _recovery_spec(session, incident, (await session.execute(select(Target))).scalar_one())
        assert sorted(c["tool"] for c in spec["calls"]) == ["get_order", "track_shipping"]
        assert spec["unproven"] == []

        # The fix is live; only track_shipping is exercised. The real agent reports tool.succeeded and the
        # real MCP server's span names the tool in the same trace.
        await target.chat(tool_then_answer("track_shipping", {"order_id": 1001}), "and now?", session="sess-h3")
        await push(api, target)
        await session.commit()
        ops = await alerts_by_op(session)
        state = {(rule, op[0], op[2]): {a.state for a in alerts} for (rule, op), alerts in ops.items() if op}
        assert state[("R11", "order-mcp", "track_shipping")] == {"resolved"}
        assert state[("R3", "support-agent", "track_shipping")] == {"resolved"}
        assert state[("R11", "order-mcp", "get_order")] == {"firing"}  # requirement 4.1: one tool never closes another
        assert state[("R3", "support-agent", "get_order")] == {"firing"}
        linked = next(a for (rule, op), al in ops.items() if rule == "R3" and op and op[2] == "track_shipping" for a in al)
        span = await session.get(Event, uuid.UUID(linked.annotations["recovery_linked_span_event_id"]))
        assert span.service == "order-mcp" and span.payload["tool_name"] == "track_shipping"
        assert span.trace_id == linked.annotations["recovery_trace_id"]
        assert linked.annotations["recovery_operation"] == "tool:track_shipping"
        # The gate stays closed while one failed operation has not recovered.
        assert incident_id not in await sweep_incident_recovery(session, now=datetime.now(UTC) + timedelta(seconds=120))
        await session.commit()

        await target.chat(tool_then_answer("get_order", {"order_id": 1001}), "my order?", session="sess-h4")
        await push(api, target)
        await session.commit()
        ops = await alerts_by_op(session)
        assert all(a.state == "resolved" for (rule, op), al in ops.items() if rule in ("R3", "R11") and op for a in al)
        assert incident_id in await sweep_incident_recovery(session, now=datetime.now(UTC) + timedelta(seconds=120))
        await session.commit()


async def test_agent_r3_needs_the_same_tool_and_a_linked_server_span(api, session, lab_db, tmp_path, settings) -> None:
    async with target_harness(lab_db, tmp_path) as target:
        await two_tool_incident(api, session, target)
    ops = await alerts_by_op(session)
    r3 = next(a for (rule, op), al in ops.items() if rule == "R3" and op == ("support-agent", "tool", "track_shipping")
              for a in al)
    now = datetime.now(UTC)

    def ev(n: int, type_: str, service: str, trace: int, **payload: object) -> Event:
        return Event(event_id=f"r3-link-{n}", tenant_id=r3.tenant_id, project_id=r3.project_id, resource_id=r3.resource_id,
                     type=type_, occurred_at=now + timedelta(seconds=n), observed_at=now, payload=payload,
                     source=f"test:{service}", provenance="observed", trace_id=f"{trace:032x}", service=service)

    attempts = [
        [ev(1, "tool.succeeded", "support-agent", 101, tool_name="track_shipping")],  # no server span at all
        [ev(2, "tool.succeeded", "support-agent", 102, tool_name="track_shipping"),  # span in another trace
         ev(3, "span.ended", "order-mcp", 103, span_kind="server", http_status=200, tool_name="track_shipping")],
        [ev(4, "tool.succeeded", "support-agent", 104, tool_name="get_order"),  # another tool, fully linked
         ev(5, "span.ended", "order-mcp", 104, span_kind="server", http_status=200, tool_name="get_order")],
        [ev(6, "span.ended", "support-agent", 106, span_kind="server", http_status=200, url_path="/chat")],  # /chat only
        [ev(7, "tool.succeeded", "support-agent", 107, tool_name="track_shipping"),  # linked span failed
         ev(8, "span.ended", "order-mcp", 107, span_kind="server", http_status=500, tool_name="track_shipping")],
        [ev(9, "tool.succeeded", "order-mcp", 109, tool_name="track_shipping"),  # another service reports it
         ev(10, "span.ended", "order-mcp", 109, span_kind="server", http_status=200, tool_name="track_shipping")],
    ]
    for batch in attempts:
        session.add_all(batch)
        await session.flush()
        await process_recoveries(session, batch)
        assert r3.state == "firing", batch[0].event_id
    # Linked success; the server span arrives in a later batch than the agent's event.
    agent = ev(11, "tool.succeeded", "support-agent", 111, tool_name="track_shipping")
    session.add(agent)
    await session.flush()
    await process_recoveries(session, [agent])
    assert r3.state == "firing"
    server = ev(12, "span.ended", "order-mcp", 111, span_kind="server", http_status=200, tool_name="track_shipping")
    session.add(server)
    await session.flush()
    await process_recoveries(session, [server])
    assert r3.state == "resolved" and r3.annotations["recovery_event_id"] == str(agent.id)
    assert r3.annotations["recovery_linked_span_event_id"] == str(server.id)
    await session.commit()


async def test_vendored_r3_rule_no_longer_closes_on_another_tools_success(api, session, lab_db, tmp_path, settings) -> None:
    """ADR-0017: tool successes are not fed to the vendored resource-wide R3 rule."""
    async with target_harness(lab_db, tmp_path) as target:
        await two_tool_incident(api, session, target)
    ops = await alerts_by_op(session)
    r3 = next(a for (rule, op), al in ops.items() if rule == "R3" and op == ("support-agent", "tool", "get_order") for a in al)
    other = Event(event_id="r3-vendored-1", tenant_id=r3.tenant_id, project_id=r3.project_id, resource_id=r3.resource_id,
                  type="tool.completed", occurred_at=datetime.now(UTC) + timedelta(seconds=1), observed_at=datetime.now(UTC),
                  payload={"tool_name": "track_shipping"}, source="test", provenance="observed", service="support-agent")
    session.add(other)
    await session.flush()
    await process_recoveries(session, [other])
    assert r3.state == "firing"


# ------------------------------------------------- correlated (child) alerts recover on their own evidence

def two_tools_one_trace(first: str, second: str, args: dict[str, object]):  # type: ignore[no-untyped-def]
    """GT-F002 run 3, fault chat 1: the agent called one tool, it failed, then it called another in the same trace."""

    def script(messages):  # type: ignore[no-untyped-def]
        from langchain_core.messages import AIMessage, ToolMessage

        done = sum(isinstance(m, ToolMessage) for m in messages)
        if done < 2 and isinstance(messages[-1], ToolMessage) or not done:
            tool = second if done else first
            return AIMessage(content="", tool_calls=[{"id": f"call_{done}", "name": tool, "args": args}])
        return AIMessage(content=f"sorry :: {str(messages[-1].content)[:200]}")

    return script


async def all_alerts(session) -> list[tuple[Alert, tuple[str, str, str] | None]]:  # type: ignore[no-untyped-def]
    session.expire_all()
    rows = (await session.execute(select(Alert).order_by(Alert.starts_at))).scalars().all()
    return [(a, await failed_operation(session, a)) for a in rows]


async def test_a_correlated_alert_is_not_closed_by_its_primarys_tool(api, session, lab_db, tmp_path, settings) -> None:
    """Negative (GT-F002 run 3): track_shipping's success does not close the get_order alerts correlated under it."""
    async with target_harness(lab_db, tmp_path) as target:
        working = target.mcp
        target.mcp = refused_server(target)
        r = await target.chat(two_tools_one_trace("track_shipping", "get_order", {"order_id": 1001}), "where is it?")
        assert r["status"] == "failed"
        await push_events_first(api, target)
        await session.commit()
        target.mcp = working

        alerts = await all_alerts(session)
        by_id = {a.id: (a, op) for a, op in alerts}
        children = [(a, op) for a, op in alerts if a.parent_alert_id and op and op[2] == "get_order"]
        # The run 3 shape: get_order alerts correlated under a track_shipping primary (MCP server and agent side).
        assert {op[0] for _, op in children} == {"order-mcp", "support-agent"}
        assert all(by_id[a.parent_alert_id][1][2] == "track_shipping" for a, _ in children)  # type: ignore[index]
        incidents = (await session.execute(select(Incident))).scalars().all()
        assert len(incidents) == 2  # R11 on order-mcp, R3 tool.failure on the agent: both hold a get_order child
        category = {i.category: i.id for i in incidents}

        # The fix is live; only track_shipping is exercised (linked agent success + MCP server span).
        await target.chat(tool_then_answer("track_shipping", {"order_id": 1001}), "and now?", session="sess-c2")
        await push(api, target)
        await session.commit()
        alerts = await all_alerts(session)
        assert all(a.state == "resolved" for a, op in alerts if op and op[2] == "track_shipping")
        still = [(a, op) for a, op in alerts if op and op[2] == "get_order"]
        assert still and all(a.state == "firing" for a, _ in still), [(op, a.state, a.annotations) for a, op in still]
        assert not any("resolved_with" in (a.annotations or {}) for a, _ in alerts)
        later = datetime.now(UTC) + timedelta(seconds=120)
        assert await sweep_incident_recovery(session, now=later) == []  # neither incident passes the gate
        await session.commit()

        # A runner-style MCP replay of get_order (no agent): the MCP server's get_order alerts close on it,
        # the agent's R3 for get_order does not (it needs the agent's own linked success).
        mcp_span = next(e for e in (await session.execute(select(Event).where(Event.service == "order-mcp",
                                                                               Event.type == "span.ended"))).scalars()
                        if (e.payload or {}).get("tool_name") == "track_shipping" and e.payload.get("http_status") == 200)
        replay = Event(event_id="runner-replay-get-order", tenant_id=mcp_span.tenant_id, project_id=mcp_span.project_id,
                       resource_id=mcp_span.resource_id, type="span.ended", occurred_at=datetime.now(UTC),
                       observed_at=datetime.now(UTC), service="order-mcp", source="otel:order-mcp", provenance="observed",
                       payload={"span_kind": "server", "http_status": 200, "tool_name": "get_order"},
                       trace_id=f"{0xabc:032x}")
        session.add(replay)
        await session.flush()
        await process_recoveries(session, [replay])
        await session.commit()
        state = {(op[0], a.rule_id): a.state for a, op in await all_alerts(session) if op and op[2] == "get_order"}
        assert state[("order-mcp", "R11")] == "resolved" and state[("order-mcp", "R3")] == "resolved"
        assert state[("support-agent", "R3")] == "firing"
        # Every alert of the order-mcp R11 incident is now proven by its own tool; the agent's incident is not.
        assert await sweep_incident_recovery(session, now=later) == [category["dependency.connection_refused"]]
        await session.commit()

        await target.chat(tool_then_answer("get_order", {"order_id": 1001}), "my order?", session="sess-c3")
        await push(api, target)
        await session.commit()
        alerts = await all_alerts(session)
        assert all(a.state == "resolved" for a, _ in alerts)
        for a, op in alerts:  # every alert, at every level, names its own operation as its recovery
            assert op and a.annotations["recovery_operation"] == f"{op[1]}:{op[2]}", (op, a.annotations)
            assert a.annotations["recovery_service"] == op[0]
        recovered = await sweep_incident_recovery(session, now=datetime.now(UTC) + timedelta(seconds=120))
        assert recovered == [category["tool.failure"]]
        await session.commit()

        # The API serves each alert's stored recovery evidence (what strict check 7 compares).
        for incident_id in category.values():
            detail = (await api.get(f"/api/v1/incidents/{incident_id}", headers=AUTH["viewer"])).json()
            for a in detail["alerts"]:
                ev = a["recovery_evidence"]["event"]
                assert ev["operation"] == a["failed_operation"] and ev["service"] == a["failed_service"], a
                assert datetime.fromisoformat(ev["occurred_at"]) == datetime.fromisoformat(a["ends_at"])
                if ev["type"] == "tool.succeeded":
                    span = a["recovery_evidence"]["linked_span"]
                    assert span["operation"] == a["failed_operation"] and span["trace_id"] == ev["trace_id"]
