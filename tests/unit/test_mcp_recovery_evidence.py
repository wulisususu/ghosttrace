# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Spec ``mcp-recovery-evidence``: which failed tools the lab acceptance replays, and how each is judged.

Requirement 2 (policy + AI Aegis gates, limits, no telemetry arguments) on the planner; requirement 1
(every failed tool replayed and judged on its own) on the Docker executor with a recorded docker
stand-in; requirement 3.1 (the agent reports ``tool.succeeded``) on the target's tool wrapper.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from ghosttrace.repair.recovery_probes import plan_recovery, probe_refusal
from ghosttrace.runner.executors import docker as d
from ghosttrace.runner.protocol import MAX_RECOVERY_TOOLS, LabAcceptanceSpec, RunOutcome
from ghosttrace.security.policy import PolicySet
from tests.unit.test_docker_executor_mcp import LAB_ENV, MANIFEST, TOOL
from tests.unit.test_docker_executor_stack import FakeDocker, ctx, executor, no_sleep  # noqa: F401

pytestmark = [pytest.mark.security]

TESTS = {"tests": {"failure_test": "f.py", "verification_test": "v.py", "regression_suite": ["r.py"]}}
PROBE = "      recovery_probe: {idempotent: true, side_effects: none, arguments: {item_id: 7}}\n"


def entry(tool: str, *, risk: str = "read", permission: str = "allow", transport: str = "mcp", confirm: bool = False,
          probe: str = PROBE) -> str:
    return (f"  - id: {tool}\n    provider: lab\n    category: support\n    name: {tool}\n    description: {tool}\n"
            f"    risk: {risk}\n    default_permission: {permission}\n    ghosttrace:\n      transport: {transport}\n"
            f"      server: s\n      capabilities: [network_outbound]\n      confirm: {str(confirm).lower()}\n" + probe)


def policy(tmp_path: Path, *entries: str) -> PolicySet:
    path = tmp_path / "tools.yaml"
    path.write_text("unregistered: deny\nessential_tools:\n" + "".join(entries), encoding="utf-8")
    return PolicySet(path)


# ------------------------------------------------------------------ requirement 2: the planner


def test_read_only_idempotent_tools_are_replayed_with_policy_arguments(tmp_path: Path) -> None:
    p = policy(tmp_path, entry("lookup_a"), entry("lookup_b"))
    plan = plan_recovery(p, [("svc-mcp", "lookup_a"), ("svc-agent", "lookup_a"), ("svc-mcp", "lookup_b")],
                         identity="demo-ada")
    assert [c["tool"] for c in plan.calls] == ["lookup_a", "lookup_b"]  # order of first failure, one probe per tool
    assert plan.calls[0]["arguments"] == {"item_id": 7, "customer_key": "demo-ada"}  # policy data, never telemetry
    assert plan.calls[0]["identity_ref"] == "seed:demo-ada" and plan.unproven == []
    assert plan.failed_on == {"lookup_a": ["svc-mcp", "svc-agent"], "lookup_b": ["svc-mcp"]}


@pytest.mark.parametrize(("kw", "reason"), [
    ({"risk": "write"}, "risk is 'write'"),
    ({"risk": "admin"}, "risk is 'admin'"),
    ({"transport": "local"}, "transport is 'local'"),
    ({"confirm": True}, "requires customer confirmation"),
    ({"permission": "block"}, "AI Aegis permission engine: block"),
    ({"probe": ""}, "no ghosttrace.recovery_probe declared"),
    ({"probe": "      recovery_probe: {idempotent: false, side_effects: none, arguments: {}}\n"}, "not declared idempotent"),
    ({"probe": "      recovery_probe: {idempotent: true, side_effects: writes, arguments: {}}\n"}, "not declared idempotent"),
    ({"probe": "      recovery_probe: {idempotent: true, side_effects: none}\n"}, "declares no arguments"),
])
def test_unsafe_or_undeclared_tools_stay_unproven(tmp_path: Path, kw: dict[str, Any], reason: str) -> None:
    p = policy(tmp_path, entry("tool_x", **kw))
    assert reason in (probe_refusal(p, "tool_x") or "")
    plan = plan_recovery(p, [("svc", "tool_x")], identity="demo-ada")
    assert plan.calls == [] and plan.unproven[0]["tool"] == "tool_x" and reason in plan.unproven[0]["reason"]


def test_unregistered_tools_are_never_replayed(tmp_path: Path) -> None:
    plan = plan_recovery(policy(tmp_path, entry("known")), [("svc", "unknown_tool")], identity="demo-ada")
    assert plan.calls == [] and plan.unproven == [{"tool": "unknown_tool", "service": "svc",
                                                   "reason": "not registered in the tool policy"}]


def test_at_most_five_tools_are_replayed(tmp_path: Path) -> None:
    names = [f"tool_{i}" for i in range(MAX_RECOVERY_TOOLS + 2)]
    plan = plan_recovery(policy(tmp_path, *(entry(n) for n in names)), [("svc", n) for n in names], identity="demo-ada")
    assert len(plan.calls) == MAX_RECOVERY_TOOLS
    assert [u["tool"] for u in plan.unproven] == names[MAX_RECOVERY_TOOLS:]
    assert all("only the first 5" in u["reason"] for u in plan.unproven)
    LabAcceptanceSpec.model_validate(TESTS | {"recovery": plan.as_spec()})


def test_the_shipped_lab_policy_replays_only_its_read_tools() -> None:
    p = PolicySet(Path(__file__).resolve().parents[2] / "policies" / "tools.yaml")
    replayable = sorted(t for t in p.registry if probe_refusal(p, t) is None)
    refused = {t: probe_refusal(p, t) for t in p.registry if probe_refusal(p, t) is not None}
    assert all(p.get(t).risk == "read" and not p.get(t).confirm for t in replayable)
    assert all(p.get(t).risk != "read" for t in refused), refused  # write/admin tools: never replayed


def test_spec_refuses_more_than_five_calls() -> None:
    with pytest.raises(ValueError):
        LabAcceptanceSpec.model_validate(TESTS | {"recovery": {"calls": [TOOL] * (MAX_RECOVERY_TOOLS + 1)}})


# ------------------------------------------------------------------ requirement 1: the runner


def test_runner_revalidates_recovery_calls() -> None:
    other = {**TOOL, "tool": "lookup_b"}
    calls, problems = d.recovery_calls({"calls": [TOOL, other, other]}, primary=TOOL)
    assert [c["tool"] for c in calls] == ["lookup_b"] and problems == []  # primary and duplicates not repeated
    calls, problems = d.recovery_calls({"calls": [TOOL] * (MAX_RECOVERY_TOOLS + 1)}, primary=None)
    assert calls == [] and "exceed the limit" in problems[0]
    calls, problems = d.recovery_calls({"calls": [{**TOOL, "tool": "Bad Name"}]}, primary=None)
    assert calls == [] and "refused" in problems[0]


def test_tool_verdict_needs_every_run_on_the_tool_route() -> None:
    ok = RunOutcome(run_index=0, exit_code=0, route="mcp:t", duration_ms=1)
    assert d.tool_verdict("t", [ok, ok], source="x")["ok"] is True
    assert d.tool_verdict("t", [], source="x")["ok"] is False  # not run is not recovered
    assert d.tool_verdict("t", [ok, RunOutcome(run_index=1, exit_code=0, route="mcp:other", duration_ms=1)], source="x")["failed"] == 1
    assert d.tool_verdict("t", [RunOutcome(run_index=0, exit_code=2, route="mcp:t", exception_type="connection_refused", duration_ms=1)],
                          source="x")["ok"] is False


class ToolDocker(FakeDocker):
    """Answers MCP probes per tool: tools in ``ok`` succeed, every other tool is refused."""

    def __init__(self, ok: set[str]) -> None:
        super().__init__()
        self.ok = ok

    async def __call__(self, args: list[str], **kw: Any) -> tuple[int, str]:  # type: ignore[override]
        if len(args) > 1 and args[1] == "run" and "support_target.client.mcp_probe" in args:
            self.calls.append(list(args))
            tool = args[args.index("support_target.client.mcp_probe") + 1]
            good = tool in self.ok
            return (0 if good else 2), json.dumps({"route": f"mcp:{tool}", "ok": good,
                                                   "error_class": None if good else "connection_refused"})
        return await super().__call__(args, **kw)


async def _business(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ok: set[str], recovery: dict[str, Any]):  # type: ignore[no-untyped-def]
    fake = ToolDocker(ok)
    monkeypatch.setattr(d, "_run", fake)
    monkeypatch.setattr(d, "validate_mount_source", lambda host, roots: Path(host))
    src = tmp_path / "deployed"
    (src / "deploy").mkdir(parents=True)
    (src / "deploy" / "lab.env").write_text(LAB_ENV, encoding="utf-8")
    spec = {"tests": {"verification_test": "faults/X/verification_test.py", "regression_suite": ["regression/r.py"]},
            "manifest": MANIFEST, "replay_runs": 3, "recovery": recovery}
    stage = await executor(tmp_path)._lab_business(ctx(tmp_path / "c"), spec, src, "lab-net", "svc-token-0123456789")
    return stage, fake


RECOVERY = {"calls": [TOOL, {**TOOL, "tool": "lookup_b"}],
            "unproven": [{"tool": "write_x", "service": "svc", "reason": "risk is 'write'"}]}


async def test_every_failed_tool_is_replayed_and_must_pass(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                           no_sleep: None) -> None:  # noqa: F811
    stage, fake = await _business(tmp_path, monkeypatch, {"track_shipping", "lookup_b"}, RECOVERY)
    probes = [c[c.index("support_target.client.mcp_probe") + 1] for c in fake.calls if "support_target.client.mcp_probe" in c]
    assert probes == ["track_shipping"] * 3 + ["lookup_b"] * 3
    assert stage.ok, stage.error
    assert [(t["tool"], t["source"], t["ok"]) for t in stage.detail["tools"]] == [
        ("track_shipping", "reproduction", True), ("lookup_b", "incident_alerts", True)]
    assert stage.detail["unproven"] == RECOVERY["unproven"]  # reported, never counted as recovered


async def test_one_tool_still_failing_fails_the_stage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                      no_sleep: None) -> None:  # noqa: F811
    stage, _ = await _business(tmp_path, monkeypatch, {"track_shipping"}, RECOVERY)
    assert not stage.ok
    assert "3/3 replays of the tool call mcp:lookup_b still fail" in (stage.error or "")
    assert "track_shipping still fail" not in (stage.error or "")


async def test_replay_budget_stops_further_tools(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                 no_sleep: None) -> None:  # noqa: F811
    clock = [0.0]

    def tick() -> float:
        clock[0] += 200
        return clock[0]

    monkeypatch.setattr(d, "_monotonic", tick)
    many = {"calls": [{**TOOL, "tool": f"lookup_{i}"} for i in range(3)]}
    stage, fake = await _business(tmp_path, monkeypatch, {"track_shipping", "lookup_0", "lookup_1", "lookup_2"}, many)
    assert not stage.ok and "replay budget" in (stage.error or "")
    assert any(t["runs"] == 0 and not t["ok"] for t in stage.detail["tools"])


# ------------------------------------------------------------------ requirement 3.1: the agent reports success


async def test_agent_tools_report_success_by_name_only() -> None:
    pytest.importorskip("support_target")
    from support_target.agent.tools import CURRENT, RequestContext, ToolCallFailed, build_tools

    class Backend:
        async def call(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
            if name == "get_order":
                raise ToolCallFailed("connection refused")
            return {"status": "in_transit", "secret_detail": "x"}

    seen: list[tuple[str, str]] = []
    tools = {t.name: t for t in build_tools(Backend(), on_tool_error=lambda n, m, **_: seen.append(("failed", n)),
                                            on_tool_success=lambda n: seen.append(("succeeded", n)))}
    token = CURRENT.set(RequestContext("s", "demo-ada", "task_1"))
    try:
        await tools["track_shipping"].ainvoke({"order_id": 1001})
        await tools["get_order"].ainvoke({"order_id": 1001})
    finally:
        CURRENT.reset(token)
    assert seen == [("succeeded", "track_shipping"), ("failed", "get_order")]
