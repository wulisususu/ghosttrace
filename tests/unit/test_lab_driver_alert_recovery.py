# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Strict check 7 of the lab driver covers every alert raised during a run, at every level.

GT-F002 run 3 (2026-11-24): chat 1 failed on ``track_shipping`` and ``get_order`` in one trace. The
``get_order`` alerts were correlated (child) alerts of a ``track_shipping`` primary and closed with it
(01:22:41), before the first ``get_order`` success (01:22:46). Check 7 then looked only at primary alerts
and passed. Each alert must now be closed by a stored success of its own failed operation, after the apply.
"""

from __future__ import annotations

import copy
import importlib.util
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
REQUESTED = "2026-11-24T01:22:21.151389+00:00"


@pytest.fixture(scope="module")
def driver():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location("lab_driver_alerts_under_test", ROOT / "scripts" / "lab" / "driver.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def span(service: str, tool: str, at: str, trace: str = "t-span", status: int = 200) -> dict[str, Any]:
    return {"event_id": f"ev-{service}-{tool}-{at}", "type": "span.ended", "service": service, "trace_id": trace,
            "occurred_at": at, "operation": f"tool:{tool}", "span_kind": "server", "http_status": status}


def agent_success(tool: str, at: str, trace: str) -> dict[str, Any]:
    return {"event_id": f"ev-agent-{tool}-{at}", "type": "tool.succeeded", "service": "support-agent", "trace_id": trace,
            "occurred_at": at, "operation": f"tool:{tool}", "span_kind": None, "http_status": None}


def alert(aid: str, rule: str, service: str, tool: str, *, end: str, event: dict[str, Any] | None,
          linked: dict[str, Any] | None = None, correlated: bool = False, rec: tuple[str, str] | None = None,
          start: str = "2026-11-24T01:07:44.249061+00:00", **notes: Any) -> dict[str, Any]:
    rec_service, rec_tool = rec or (service, tool)
    return {"id": aid, "rule_id": rule, "state": "resolved", "starts_at": start, "ends_at": end, "correlated": correlated,
            "failed_service": service, "failed_operation": f"tool:{tool}", "resource_id": "r-1",
            "annotations": {"recovery_operation": f"tool:{rec_tool}", "recovery_service": rec_service,
                            "recovery_resource_id": "r-2", **notes},
            "recovery_evidence": {"event": event, "linked_span": linked}}


# Each alert closed by a success of its own tool, after the apply (the corrected behaviour).
T1, T2, T3 = "2026-11-24T01:22:41.016300+00:00", "2026-11-24T01:22:46.835458+00:00", "2026-11-24T01:23:05.000000+00:00"
GOOD = [
    alert("a1", "R11", "order-mcp", "track_shipping", end=T1, event=span("order-mcp", "track_shipping", T1)),
    alert("a2", "R11", "order-mcp", "get_order", end=T2, event=span("order-mcp", "get_order", T2), correlated=True),
    alert("a3", "R3", "support-agent", "get_order", end=T3, correlated=True,
          event=agent_success("get_order", T3, "t-chat"), linked=span("order-mcp", "get_order", T3, "t-chat")),
]
# GT-F002 run 3 as stored: the correlated get_order alert closed with its track_shipping primary.
RUN3_CHILD = alert("c1", "R11", "order-mcp", "get_order", end=T1, event=span("order-mcp", "track_shipping", T1),
                   correlated=True, rec=("order-mcp", "track_shipping"))


@pytest.mark.parametrize("a", GOOD, ids=lambda a: a["id"])
def test_an_alert_closed_by_its_own_success_after_the_apply_passes(driver, a) -> None:  # type: ignore[no-untyped-def]
    assert driver.alert_recovery_problems(a, driver.ts(REQUESTED)) == []


def test_run_3_correlated_get_order_alert_closed_by_track_shipping_fails(driver) -> None:  # type: ignore[no-untyped-def]
    problems = driver.alert_recovery_problems(RUN3_CHILD, driver.ts(REQUESTED))
    assert any("recovery order-mcp/tool:track_shipping != order-mcp/tool:get_order" in p for p in problems)
    assert any("recovery event is order-mcp/tool:track_shipping" in p for p in problems)


def bad(**change: Any) -> dict[str, Any]:
    a = copy.deepcopy(GOOD[2])
    for key, value in change.items():
        target = a
        *path, last = key.split("__")
        for part in path:
            target = target[part]
        target[last] = value
    return a


@pytest.mark.parametrize(("a", "expected"), [
    (bad(state="firing"), "state firing"),
    (bad(annotations__resolved_with="a1"), "resolved with alert a1"),
    (bad(recovery_evidence={"event": None, "linked_span": None}), "no stored recovery event"),
    (bad(ends_at=T1), "closed at"),  # the alert's close time is not its recovery event's time
    (bad(recovery_evidence__linked_span=None), "without a linked 2xx/3xx server span"),
    (bad(recovery_evidence__linked_span=span("order-mcp", "track_shipping", T3, "t-chat")), "without a linked"),
    (bad(recovery_evidence__linked_span=span("order-mcp", "get_order", T3, "another-trace")), "without a linked"),
    (bad(recovery_evidence__linked_span=span("order-mcp", "get_order", T3, "t-chat", status=500)), "without a linked"),
    (bad(failed_operation=None), "names no failed operation"),
], ids=["firing", "cascade-marker", "no-evidence", "time-mismatch", "no-linked-span", "linked-other-tool",
        "linked-other-trace", "linked-5xx", "no-operation"])
def test_an_alert_without_its_own_evidence_fails(driver, a, expected) -> None:  # type: ignore[no-untyped-def]
    assert any(expected in p for p in driver.alert_recovery_problems(a, driver.ts(REQUESTED)))


def test_a_recovery_before_this_runs_apply_fails(driver) -> None:  # type: ignore[no-untyped-def]
    early = "2026-11-24T01:20:00+00:00"
    a = alert("e", "R11", "order-mcp", "get_order", end=early, event=span("order-mcp", "get_order", early))
    assert any("before this run's apply" in p for p in driver.alert_recovery_problems(a, driver.ts(REQUESTED)))


def test_a_health_check_or_container_restart_is_not_a_recovery(driver) -> None:  # type: ignore[no-untyped-def]
    health = {**span("order-mcp", "get_order", T2), "operation": "route:/health"}
    restart = {**span("order-mcp", "get_order", T2), "type": "container.start", "span_kind": None, "http_status": None}
    for ev in (health, restart):
        a = alert("h", "R11", "order-mcp", "get_order", end=T2, event=ev)
        assert driver.alert_recovery_problems(a, driver.ts(REQUESTED)), ev


def test_failed_tools_cover_correlated_alerts(driver) -> None:  # type: ignore[no-untyped-def]
    assert driver.failed_tools_of([{"failed_operation": "tool:track_shipping", "starts_at": "1"},
                                   {"failed_operation": "tool:get_order", "starts_at": "2", "correlated": True},
                                   {"failed_operation": "route:/orders/1001", "starts_at": "3"},
                                   {"failed_operation": None, "starts_at": "4"}]) == ["track_shipping", "get_order"]


def test_agent_prompts_come_from_the_tool_policy(driver) -> None:  # type: ignore[no-untyped-def]
    prompts = driver.agent_prompts()
    import yaml

    declared = {e["id"] for e in yaml.safe_load((ROOT / "policies" / "tools.yaml").read_text())["essential_tools"]
                if (e.get("ghosttrace") or {}).get("agent_prompt")}
    assert set(prompts) == declared and declared  # read from the owner's policy file, not the driver


def test_a_failed_tool_without_a_prompt_stays_unproven(driver, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    asked: list[str] = []
    monkeypatch.setattr(driver, "chat", lambda text, session: asked.append(text) or {"status": "succeeded",
                                                                                     "failed_tools": []})
    out = driver.agent_tool_chats(["tool_a", "tool_b"], {"tool_a": "question a?"}, "9")
    assert asked == ["question a?"] and [c["tool"] for c in out["chats"]] == ["tool_a"]
    assert out["unproven"] == [{"tool": "tool_b", "reason": "no ghosttrace.agent_prompt declared"}]


# ---------------------------------------------------------------- strict_checks end to end, against a fake API

INJECT = "2026-11-24T01:07:43.114657+00:00"
RESTORE = "2026-11-24T01:23:49.443616+00:00"


def facts(**over: Any) -> dict[str, Any]:
    tools = ["track_shipping", "get_order"]
    steps = [
        {"step": "inject", "at": INJECT, "mode": "real", "attested": True, "status": "running", "faulty_commit": "f"},
        {"step": "fault_chats", "chats": [{"status": "failed", "failed_tools": [
            {"tool": "track_shipping", "error_class": "connection_refused"}]}]},
        {"step": "incident", "category": "dependency.connection_refused"},
        {"step": "diagnosis", "generated_by": "rules_and_llm", "llm": {"status": "ok"}, "rule": "R11",
         "location": {"file": "deploy/lab.env", "line": 2, "authorized": True}},
        {"step": "reproduction", "result": "reproduced", "mode": "real", "input": {"tool": "track_shipping"}},
        {"step": "after_apply", "at": "2026-11-24T01:22:55+00:00"},
        {"step": "after_chat", "chat_at": "2026-11-24T01:22:57+00:00", "live_patch": True, "status": "succeeded"},
        {"step": "agent_tool_chats", "chat_at": "2026-11-24T01:23:00+00:00", "live_patch": True, "unproven": [],
         "chats": [{"tool": t, "status": "succeeded", "failed_tools": []} for t in tools]},
        {"step": "restore", "status": "restored", "verified": True, "attested": True},
    ]
    drop = over.pop("drop", None)
    return {"steps": [s for s in steps if s["step"] != drop], "patch": "p", "incident": "i", "experiment": "x", **over}


def fake_api(main_alerts: list[dict[str, Any]], other_alerts: list[dict[str, Any]] | None = None):  # type: ignore[no-untyped-def]
    resolved = "2026-11-24T01:24:20+00:00"
    pages = {
        "/incidents/i": {"id": "i", "alerts": main_alerts, "resolved_at": resolved, "workflow_status": "resolved",
                         "state": "resolved"},
        "/incidents/j": {"id": "j", "alerts": other_alerts or []},
        "/incidents?limit=100": {"items": [{"id": "i", "last_seen": T1}, {"id": "j", "last_seen": T1},
                                           {"id": "old", "last_seen": "2026-11-23T00:00:00+00:00"}]},
        "/patches/p": {"files": ["deploy/lab.env"], "model_provenance": {"generated_by": "llm"}},
        "/patches/p/lab-applies": [{"id": "la"}],
        "/lab-applies/la": {"approval_id": "ap", "status": "business_recovered", "history": [
            {"to": "requested", "at": REQUESTED}, {"to": "business_recovered", "at": "2026-11-24T01:22:51+00:00"}],
            "acceptance": {"attested": True, "report": {"stages": [{"stage": "business_recovered", "runs": [],
                           "detail": {"tools": [{"tool": "track_shipping", "ok": True}, {"tool": "get_order", "ok": True}],
                                      "unproven": []}}]}}},
        "/patches/p/approvals": [{"id": "ap", "actor_id": "approver", "consumed_at": REQUESTED,
                                  "created_at": "2026-11-24T01:22:09+00:00"}],
        "/lab/experiments/x": {"deadline": "2026-11-24T01:37:33+00:00", "history": [
            {"to": "restore_requested", "at": RESTORE}]},
        "/patches/p/verifications": [{"verified": True, "execution_mode": "real", "result": "PASSED"}],
    }

    def call(method: str, path: str, **_: Any) -> Any:
        if path == "/incidents/old":
            raise AssertionError("an incident last seen before the inject is not read")
        return copy.deepcopy(pages[path])

    return call


def checks_by_name(report: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {c["name"]: c for c in report["checks"]}


def test_strict_pass_needs_every_alert_closed_by_its_own_tool(driver, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(driver, "call", fake_api(GOOD))
    report = driver.strict_checks(facts(), owner_probe_at=None, kind="mcp")
    assert report["verdict"] == "STRICT_PASS", [c for c in report["checks"] if not c["ok"]]


def test_strict_check_7_fails_the_run_3_shape(driver, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """Negative: track_shipping's success must not count for a get_order alert that had not recovered."""
    monkeypatch.setattr(driver, "call", fake_api([GOOD[0], RUN3_CHILD, GOOD[2]]))
    c7 = checks_by_name(driver.strict_checks(facts(), owner_probe_at=None, kind="mcp"))["7_alerts_closed_by_business_route_not_health"]
    assert not c7["ok"]
    [child] = [a for a in c7["alerts"] if a["problems"]]
    assert child["correlated"] and child["failed"] == "tool:get_order" and child["recovery"] == "tool:track_shipping"


def test_strict_check_7_covers_the_runs_other_incidents(driver, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """Run 3: the agent's R3 alerts formed a second incident (tool.failure); its get_order child also closed early."""
    agent_child = alert("j2", "R3", "support-agent", "get_order", end=T1, correlated=True,
                        event=agent_success("track_shipping", T1, "t1"), linked=span("order-mcp", "track_shipping", T1, "t1"),
                        rec=("support-agent", "track_shipping"))
    monkeypatch.setattr(driver, "call", fake_api(GOOD, [agent_child]))
    c7 = checks_by_name(driver.strict_checks(facts(), owner_probe_at=None, kind="mcp"))["7_alerts_closed_by_business_route_not_health"]
    assert not c7["ok"] and [a["incident"] for a in c7["alerts"] if a["problems"]] == ["j"]


def test_a_firing_correlated_alert_fails_checks_2_7_and_8(driver, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    still = {**copy.deepcopy(GOOD[1]), "state": "firing", "ends_at": None, "recovery_evidence": None}
    monkeypatch.setattr(driver, "call", fake_api([GOOD[0], still]))
    c = checks_by_name(driver.strict_checks(facts(), owner_probe_at=None, kind="mcp"))
    assert not c["2_alerts_fired_and_incident_open_until_apply"]["ok"]
    assert not c["7_alerts_closed_by_business_route_not_health"]["ok"]
    assert not c["8_resolved_after_recovery_and_stable_window"]["ok"]


@pytest.mark.parametrize("change", [
    {"drop": "agent_tool_chats"},
    {"steps_patch": {"unproven": [{"tool": "get_order", "reason": "no ghosttrace.agent_prompt declared"}]}},
    {"steps_patch": {"live_patch": False}},
    {"steps_patch": {"chats": [{"tool": "track_shipping", "status": "succeeded", "failed_tools": []}]}},
    {"steps_patch": {"chats": [{"tool": "track_shipping", "status": "succeeded", "failed_tools": []},
                               {"tool": "get_order", "status": "failed", "failed_tools": [
                                   {"tool": "get_order", "error_class": "connection_refused"}]}]}},
    {"steps_patch": {"chat_at": "2026-11-24T01:24:00+00:00"}},  # after the restore request
], ids=["missing", "unproven", "not-live", "tool-not-asked", "tool-chat-failed", "after-restore"])
def test_check_6_needs_a_live_agent_success_for_every_failed_tool(driver, monkeypatch, change) -> None:  # type: ignore[no-untyped-def]
    f = facts(drop=change.get("drop"))
    for s in f["steps"]:
        if s["step"] == "agent_tool_chats":
            s.update(change.get("steps_patch", {}))
    monkeypatch.setattr(driver, "call", fake_api(GOOD))
    assert not checks_by_name(driver.strict_checks(f, owner_probe_at=None, kind="mcp"))[
        "6_mcp_tool_and_agent_task_succeed_after_fix"]["ok"]
