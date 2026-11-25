# SPDX-License-Identifier: Apache-2.0
# Provenance: original (calls AI Aegis A3 aegis.core.tool_permissions.engine.evaluate_tool_call)
"""Which failed tool operations the lab acceptance may replay (spec ``mcp-recovery-evidence``).

The business check after an approved apply must prove every tool operation that failed in the
incident, not only the reproduction manifest's tool. The tools come from the incident's real failure
evidence (the source events of its alerts). A tool is replayed automatically only when the target's
tool policy says that is safe:

* registered, ``risk: read``, ``transport: mcp``, no customer confirmation;
* the AI Aegis permission engine (A3) allows it;
* the registry entry declares ``ghosttrace.recovery_probe`` with ``idempotent: true``,
  ``side_effects: none`` and the probe arguments (seeded fictional lab data, owner-controlled).

Arguments never come from telemetry (L11 redacts them). Every other failed tool is reported as
``unproven`` with the reason; its alerts then stay open until real traffic proves it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from aegis.core.tool_permissions.engine import evaluate_tool_call
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ghosttrace.db.models import Alert, Incident
from ghosttrace.incidents.detection import failed_operation
from ghosttrace.runner.protocol import MAX_RECOVERY_TOOLS, MAX_RUNS_PER_TOOL, McpToolCallSpec
from ghosttrace.security.policy import PolicySet

__all__ = ["MAX_RECOVERY_TOOLS", "MAX_RUNS_PER_TOOL", "RecoveryPlan", "failed_tools", "plan_recovery",
           "probe_refusal", "recovery_plan"]


@dataclass
class RecoveryPlan:
    calls: list[dict[str, Any]] = field(default_factory=list)  # McpToolCallSpec dumps, in order of first failure
    unproven: list[dict[str, str]] = field(default_factory=list)  # {"tool", "service", "reason"}
    failed_on: dict[str, list[str]] = field(default_factory=dict)  # tool -> services whose alerts name it

    def as_spec(self) -> dict[str, Any]:
        return {"calls": self.calls, "unproven": self.unproven, "failed_on": self.failed_on}


async def failed_tools(session: AsyncSession, incident: Incident) -> list[tuple[str, str]]:
    """Distinct (service, tool) named by the source events of all the incident's alerts, by first failure."""

    alerts = (await session.execute(
        select(Alert).where(Alert.project_id == incident.project_id, Alert.fingerprint == incident.fingerprint)
        .order_by(Alert.starts_at, Alert.id))).scalars().all()
    seen: list[tuple[str, str]] = []
    for alert in alerts:
        op = await failed_operation(session, alert)
        if op is None or op[1] != "tool":
            continue
        key = (op[0], op[2])
        if key not in seen:
            seen.append(key)
    return seen


def probe_refusal(policy: PolicySet, tool: str) -> str | None:
    """Why ``tool`` may not be replayed automatically, or None when the policy allows it."""

    entry = policy.registry.get(tool)
    rule = policy.get(tool)
    if entry is None or not rule.registered:
        return "not registered in the tool policy"
    if rule.risk != "read":
        return f"risk is {rule.risk!r}, only read-only tools are replayed"
    if rule.transport != "mcp":
        return f"transport is {rule.transport!r}, not mcp"
    if rule.confirm:
        return "requires customer confirmation"
    verdict = evaluate_tool_call(tool, policy.registry)  # A3: the unmodified Aegis permission engine
    if verdict.action != "allow":
        return f"AI Aegis permission engine: {verdict.action} ({verdict.reason})"
    probe = (entry.get("ghosttrace") or {}).get("recovery_probe")
    if not isinstance(probe, dict):
        return "no ghosttrace.recovery_probe declared"
    if probe.get("idempotent") is not True or probe.get("side_effects") != "none":
        return "recovery_probe is not declared idempotent with side_effects: none"
    if not isinstance(probe.get("arguments"), dict):
        return "recovery_probe declares no arguments"
    return None


def plan_recovery(policy: PolicySet, tools: list[tuple[str, str]], *, identity: str,
                  limit: int = MAX_RECOVERY_TOOLS) -> RecoveryPlan:
    plan = RecoveryPlan()
    for service, tool in tools:
        if tool in plan.failed_on:  # the same tool seen from another service (agent and MCP server): one probe
            plan.failed_on[tool].append(service)
            continue
        plan.failed_on[tool] = [service]
        reason = probe_refusal(policy, tool)
        if reason is None and len(plan.calls) >= limit:
            reason = f"more than {limit} replayable tools failed; only the first {limit} are replayed"
        spec: McpToolCallSpec | None = None
        if reason is None:
            probe = policy.registry[tool]["ghosttrace"]["recovery_probe"]
            arguments = {**dict(probe["arguments"]), "customer_key": identity}
            try:
                spec = McpToolCallSpec.model_validate({"tool": tool, "arguments": arguments,
                                                       "identity_ref": f"seed:{identity}"})
            except ValueError as exc:
                reason = f"recovery_probe arguments are not a valid tool call: {exc}"[:300]
        if spec is None:
            if len(plan.unproven) < 50:
                plan.unproven.append({"tool": tool[:64], "service": service[:128], "reason": str(reason)[:300]})
        else:
            plan.calls.append(spec.model_dump())
    return plan


async def recovery_plan(session: AsyncSession, incident: Incident, policy: PolicySet, *, identity: str) -> RecoveryPlan:
    return plan_recovery(policy, await failed_tools(session, incident), identity=identity)
