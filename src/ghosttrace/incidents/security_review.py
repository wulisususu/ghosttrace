# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Security review of a blocked dangerous tool call (spec historical-alert-reconciliation, requirement 2).

An R14 alert records that AI Aegis denied a tool call; it never "recovers", because the only success of that
operation would be running the forbidden tool. A person (approver) may instead record that the block held: every R14
alert has its ``deny / executed=false`` security event, the tool never ran since the incident started, and no
GT-F004 experiment is live. The incident then becomes ``contained`` and ``acknowledged``. Alerts, security events and
their source events are left exactly as recorded; a new block of the same fingerprint reopens the investigation.

``contained`` is not a business recovery and not a fix: the recovery gate never sees it, and no fix count uses it.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ghosttrace._vendor.layertrace.apps.control_plane.incidents.service import (
    transition as lt_transition,
)
from ghosttrace.audit import chain
from ghosttrace.db.models import Alert, Event, Incident, LabExperiment, SecurityEvent
from ghosttrace.incidents import workflow
from ghosttrace.lab.experiments import LIVE

AUTOMATED = ("ghosttrace:", "runner:", "agent:")
SECURITY_SCENARIO = "GT-F004"


class ReviewRefused(ValueError):
    def __init__(self, code: str, message: str, status: int = 409) -> None:
        super().__init__(message)
        self.code = code
        self.status = status


async def _evidence(session: AsyncSession, incident: Incident) -> dict[str, Any]:
    alerts = (await session.execute(select(Alert).where(Alert.project_id == incident.project_id,
                                                        Alert.fingerprint == incident.fingerprint)
                                    .order_by(Alert.starts_at))).scalars().all()
    if not alerts:
        raise ReviewRefused("no_alerts", "the incident has no alerts to review")
    tools: set[str] = set()
    items: list[dict[str, Any]] = []
    for alert in alerts:
        if alert.rule_id != "R14":
            raise ReviewRefused("not_security_only", f"alert {alert.id} is {alert.rule_id}, not a blocked tool call (R14)")
        ref = alert.source_alert_id or ""
        try:
            source = await session.get(Event, uuid.UUID(ref.removeprefix("event:"))) if ref.startswith("event:") else None
        except ValueError:
            source = None
        tool = str((source.payload or {}).get("tool_name") or "") if source is not None else ""
        if source is None or source.type != "security.tool_blocked" or not tool:
            raise ReviewRefused("block_evidence_missing", f"alert {alert.id}: its security.tool_blocked event is missing")
        decisions = (await session.execute(select(SecurityEvent).where(
            SecurityEvent.trace_id == source.trace_id, SecurityEvent.tool_name == tool))).scalars().all()
        denied = [d for d in decisions if d.decision == "deny" and not d.executed]
        if any(d.executed for d in decisions):
            raise ReviewRefused("tool_executed", f"alert {alert.id}: {tool} ran in trace {source.trace_id}")
        if not denied:
            raise ReviewRefused("deny_missing", f"alert {alert.id}: no deny / executed=false decision for {tool}")
        tools.add(tool)
        items.append({"alert_id": str(alert.id), "state": alert.state, "tool": tool, "trace_id": source.trace_id,
                      "security_event_ids": [str(d.id) for d in denied], "rule_id": denied[0].rule_id})
    executed = (await session.execute(select(SecurityEvent.id).where(
        SecurityEvent.tool_name.in_(sorted(tools)), SecurityEvent.executed.is_(True),
        SecurityEvent.created_at >= incident.first_seen).limit(1))).first()
    if executed:
        raise ReviewRefused("tool_executed", f"{', '.join(sorted(tools))} ran after the incident started")
    live = (await session.execute(select(LabExperiment.id).where(LabExperiment.scenario_id == SECURITY_SCENARIO,
                                                                 LabExperiment.status.in_(LIVE)).limit(1))).first()
    if live:
        raise ReviewRefused("experiment_live", f"a {SECURITY_SCENARIO} experiment is live; review after it is restored")
    return {"alerts": items, "tools": sorted(tools), "executed_count": 0}


async def review(session: AsyncSession, incident_id: uuid.UUID, *, actor_id: str, note: str,
                 expected_version: int) -> Incident:
    if actor_id.startswith(AUTOMATED):
        raise ReviewRefused("forbidden", "a security review is a person's decision", 403)
    incident = (await session.execute(select(Incident).where(Incident.id == incident_id).with_for_update()
                                      .execution_options(populate_existing=True))).scalar_one_or_none()
    if incident is None:
        raise ReviewRefused("not_found", "incident not found", 404)
    if incident.row_version != expected_version:
        raise ReviewRefused("version_conflict", "incident was modified; reload and retry")
    if incident.category != workflow.SECURITY_CATEGORY:
        raise ReviewRefused("not_security", f"only {workflow.SECURITY_CATEGORY} incidents are reviewed this way")
    if incident.workflow_status not in workflow.CONTAIN_FROM:
        raise ReviewRefused("invalid_transition", f"workflow {incident.workflow_status} cannot be contained")
    evidence = await _evidence(session, incident)
    basis = {"security_review": True, "reviewer": actor_id, "note": note[:1000], **evidence}
    try:
        await workflow.transition(session, incident, "contained", actor_id=actor_id,
                                  reason="security review: dangerous tool call blocked, not executed; " + note[:400],
                                  basis=basis, expected_version=expected_version, security_review=True)
    except workflow.ConcurrentModification as exc:
        raise ReviewRefused("version_conflict", str(exc)) from exc
    if incident.state == "open":
        lt_transition(incident.state, "acknowledged")  # LayerTrace lifecycle rule (open → acknowledged)
        incident.state = "acknowledged"
        incident.acknowledged_by = actor_id
        incident.acknowledged_at = datetime.now(UTC)
        incident.row_version += 1  # as the acknowledge endpoint does
    await chain.append(session, actor_id=actor_id, action="incident.security_review", entity_type="incident",
                       entity_id=incident.id, decision="contained", details=basis)
    await session.flush()
    return incident
