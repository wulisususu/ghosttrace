# SPDX-License-Identifier: Apache-2.0
# Provenance: upstream-dependency
# Uses (vendored LayerTrace@2c50073): incidents/event_alerts.py (process_event_alerts,
#   process_event_recoveries, ALERTABLE_EVENT_TYPES, RULE_TITLES, fingerprinting, reopen),
#   incidents/recovery.py (evaluate_recovery: all alerts resolved + stable window + fresh sources).
"""Incident detection and recovery.

LayerTrace's alerting turns alertable events into ``Alert`` rows and aggregates
them per ``(project, rule, resource)`` fingerprint into ``Incident`` rows.
GhostTrace registers its own alertable event types (R10–R14) on that same
mechanism and adds **trace-level correlation** (PRD FR-03: explicit trace/task
id first): among the alertable events of one trace only the most specific,
most downstream failure becomes the incident's primary alert; the others are
linked as correlated alerts of the same incident instead of opening new ones.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ghosttrace._vendor.layertrace.apps.control_plane.incidents import event_alerts as lt_alerts
from ghosttrace._vendor.layertrace.apps.control_plane.incidents.recovery import evaluate_recovery
from ghosttrace.db.models import Alert, Event, Incident, Project, Relationship, TaskRun
from ghosttrace.incidents import workflow
from ghosttrace.projects import ensure_default_target

# GhostTrace alertable event types → (rule, incident severity); registered on LayerTrace's table.
GT_ALERT_TYPES: dict[str, tuple[str, str]] = {
    "http.request.failed": ("R10", "P2"),
    "dependency.connection_refused": ("R11", "P2"),
    "http.unavailable": ("R12", "P2"),
    "agent.tool_loop": ("R13", "P3"),
    "security.tool_blocked": ("R14", "P1"),
}
GT_RULE_TITLES = {
    "R10": "Application code exception (HTTP 5xx)",
    "R11": "Dependency connection refused",
    "R12": "Service unavailable (HTTP 503)",
    "R13": "Agent tool-call loop",
    "R14": "Dangerous tool call blocked",
}
RULE_CATEGORY = {
    "R0": "infrastructure.process_exit",
    "R1": "infrastructure.oom",
    "R2": "infrastructure.cpu_quota",
    "R3": "tool.failure",
    "R4": "infrastructure.resource_pressure",
    "R10": "application.code_exception",
    "R11": "dependency.connection_refused",
    "R12": "dependency.unavailable",
    "R13": "agent.tool_loop",
    "R14": "security.blocked_tool",
}
# Lower = more specific root symptom when several fire in one trace.
RULE_PRIORITY = {"R10": 0, "R12": 1, "R11": 2, "R14": 3, "R13": 4, "R3": 5, "R0": 6, "R1": 6, "R2": 7, "R4": 8}

lt_alerts.ALERTABLE_EVENT_TYPES.update(GT_ALERT_TYPES)
lt_alerts.RULE_TITLES.update(GT_RULE_TITLES)
ALERTABLE = dict(lt_alerts.ALERTABLE_EVENT_TYPES)
DEFAULT_SETTLE_SECONDS = 3.0


async def _already_alerted(session: AsyncSession, events: list[Event]) -> set[uuid.UUID]:
    if not events:
        return set()
    ids = [f"event:{e.id}" for e in events]
    rows = (await session.execute(
        select(Alert.source_alert_id).where(Alert.source == "event", Alert.source_alert_id.in_(ids))
    )).scalars().all()
    return {uuid.UUID(r.split(":", 1)[1]) for r in rows if r}


async def _downstream_rank(session: AsyncSession, resource_ids: set[uuid.UUID]) -> dict[uuid.UUID, int]:
    """Number of other failing resources that (transitively, depth 3) depend on each resource."""

    if not resource_ids:
        return {}
    edges = (await session.execute(
        select(Relationship.from_id, Relationship.to_id).where(
            Relationship.type == "depends_on", Relationship.valid_to.is_(None))
    )).all()
    callers: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    for src, dst in edges:
        callers[dst].add(src)
    rank: dict[uuid.UUID, int] = {}
    for rid in resource_ids:
        seen: set[uuid.UUID] = set()
        frontier = {rid}
        for _ in range(3):
            frontier = {c for f in frontier for c in callers.get(f, set())} - seen
            seen |= frontier
        rank[rid] = len(seen & resource_ids)
    return rank


def _alertable(event: Event) -> bool:
    if event.type not in ALERTABLE or event.resource_id is None:
        return False
    if event.type == "http.request.failed":
        # Only unhandled exceptions (a recorded exception on the server span) are R10 code faults.
        return bool((event.payload or {}).get("exception_type"))
    return True


async def detect_incidents(
    session: AsyncSession,
    project: Project,
    *,
    events: list[Event] | None = None,
    settle_seconds: float = DEFAULT_SETTLE_SECONDS,
    now: datetime | None = None,
) -> list[Incident]:
    now = now or datetime.now(UTC)
    if events is None:
        horizon = now - timedelta(hours=6)
        events = list((await session.execute(
            select(Event).where(Event.project_id == project.uuid, Event.type.in_(ALERTABLE.keys()),
                                Event.occurred_at >= horizon)
        )).scalars().all())
    candidates = [e for e in events if _alertable(e)]
    done = await _already_alerted(session, candidates)
    candidates = [e for e in candidates if e.id not in done]
    groups: dict[str, list[Event]] = defaultdict(list)
    for event in candidates:
        groups[event.trace_id or f"event:{event.id}"].append(event)

    touched: list[Incident] = []
    target = await ensure_default_target(session)
    for group in groups.values():
        trace_id = group[0].trace_id
        if trace_id and settle_seconds > 0 and not await _trace_settled(session, project, trace_id, now, settle_seconds):
            continue
        rank = await _downstream_rank(session, {e.resource_id for e in group if e.resource_id})
        group.sort(key=lambda e: (RULE_PRIORITY.get(ALERTABLE[e.type][0], 99),
                                  -rank.get(e.resource_id, 0) if e.resource_id else 0, e.occurred_at))
        primary, secondary = group[0], group[1:]
        before = {i.id for i in (await session.execute(select(Incident.id).where(Incident.project_id == project.uuid))).all()}
        await lt_alerts.process_event_alerts(session, [primary])
        rule_id = ALERTABLE[primary.type][0]
        fingerprint = lt_alerts._fingerprint(primary.project_id, rule_id, primary.resource_id)
        incident = (await session.execute(
            select(Incident).where(Incident.project_id == project.uuid, Incident.fingerprint == fingerprint)
        )).scalar_one_or_none()
        if incident is None:
            continue
        primary_alert = (await session.execute(
            select(Alert).where(Alert.source == "event", Alert.source_alert_id == f"event:{primary.id}")
        )).scalar_one_or_none()
        for other in secondary:
            session.add(Alert(
                tenant_id=other.tenant_id, project_id=other.project_id, rule_id=ALERTABLE[other.type][0],
                rule_version="1.0.0", fingerprint=fingerprint, resource_id=None, state="firing",
                severity=other.severity, starts_at=other.occurred_at, source="event",
                source_alert_id=f"event:{other.id}", provenance=other.provenance,
                parent_alert_id=primary_alert.id if primary_alert else None,
                annotations={"event_type": other.type, "correlated_by": "trace_id",
                             "resource_id": str(other.resource_id), "trace_id": trace_id},
            ))
        task = None
        if trace_id:
            task = (await session.execute(select(TaskRun).where(TaskRun.trace_id == trace_id))).scalar_one_or_none()
        incident.trace_id = incident.trace_id or trace_id
        incident.task_id = incident.task_id or (task.task_id if task else (primary.correlation or {}).get("task_id"))
        incident.target_id = incident.target_id or target.id
        incident.category = incident.category or RULE_CATEGORY.get(rule_id)
        incident.title = incident.title if incident.id in before else f"{rule_id} {GT_RULE_TITLES.get(rule_id) or lt_alerts.RULE_TITLES.get(rule_id, '')}"
        await session.flush()
        basis: dict[str, Any] = {"primary_event": str(primary.id), "event_type": primary.type, "rule_id": rule_id,
                                 "trace_id": trace_id, "correlated_events": [str(e.id) for e in secondary],
                                 "correlation": "explicit trace_id" if trace_id else "single event"}
        if incident.id not in before:
            await workflow.record_creation(session, incident.id, basis=basis)
        elif incident.workflow_status == "resolved" and incident.state == "open":
            await workflow.transition(session, incident, "investigating", actor_id="ghosttrace:detector",
                                      reason="same fingerprint fired again after resolution", basis=basis)
        elif incident.workflow_status == "contained":
            # A security review does not hide a new block: the vendored lifecycle keeps an acknowledged incident
            # acknowledged (no reopen), so the new alert itself is the trigger (spec historical-alert-reconciliation 2.5).
            await workflow.transition(session, incident, "investigating", actor_id="ghosttrace:detector",
                                      reason="dangerous tool call blocked again after the security review", basis=basis)
        touched.append(incident)
    if touched:
        await session.flush()
    return touched


async def _trace_settled(session: AsyncSession, project: Project, trace_id: str, now: datetime, settle: float) -> bool:
    task = (await session.execute(select(TaskRun.status).where(TaskRun.trace_id == trace_id))).scalar_one_or_none()
    if task is not None and task != "running":
        return True
    latest = (await session.execute(
        select(Event.ingested_at).where(Event.project_id == project.uuid, Event.trace_id == trace_id)
        .order_by(Event.ingested_at.desc()).limit(1)
    )).scalar_one_or_none()
    return latest is None or (now - latest).total_seconds() >= settle


# ---------------------------------------------------------------- recovery

GT_RECOVERY_RULES = ("R10", "R11", "R12")
# ADR-0017 (spec mcp-recovery-evidence): R3 (tool failed) recovers per tool, not per resource.
SPAN_RECOVERY_RULES = (*GT_RECOVERY_RULES, "R3")
TOOL_SUCCESS_TYPES = frozenset({"tool.succeeded", "tool.completed", "tool.recovered"})


async def process_recoveries(session: AsyncSession, events: list[Event]) -> int:
    """Resolve alerts from fresh explicit success observations of the same operation.

    LayerTrace rules use the vendored ``process_event_recoveries``. GhostTrace rules resolve only
    when the same service (project + service name) completes the *operation that failed* (the
    alert's source event: its MCP tool, else its HTTP route) with a 2xx/3xx *after* the alert
    started. Any other request — a health check, another route or tool, a 4xx — is not a business
    success. The instance may differ: an approved fix is deployed as a new container, and its
    success on the failed operation is the business recovery. An alert whose source event names no
    operation is never resolved from spans (fail closed).

    Every alert is matched on its own: a trace-correlated (child) alert is not resolved with its primary
    alert. GT-F002 run 3 (2026-11-24): one trace failed on two tools; the second tool's alerts were
    children of the first tool's primary and closed with it, before any success of their own tool.
    """

    # The vendored resource-wide R3 rule would close every R3 of an instance on *any* tool's success;
    # tool successes go to the per-tool linked rule below instead (ADR-0017). The vendored code is unchanged.
    resolved = await lt_alerts.process_event_recoveries(session, [e for e in events if e.type not in TOOL_SUCCESS_TYPES])
    resolved += await process_tool_recoveries(session, events)
    operations: dict[uuid.UUID, tuple[str, str, str] | None] = {}
    for event in events:
        if event.type != "span.ended" or not event.service:
            continue
        p = event.payload or {}
        status = p.get("http_status")
        op_here = _operation_of(p)
        if p.get("span_kind") != "server" or not isinstance(status, int) or not 200 <= status < 400 or op_here is None:
            continue
        alerts = (await session.execute(
            select(Alert).where(Alert.project_id == event.project_id, Alert.rule_id.in_(SPAN_RECOVERY_RULES),
                                Alert.state == "firing", Alert.starts_at < event.occurred_at)
        )).scalars().all()
        for alert in alerts:
            if alert.id not in operations:
                operations[alert.id] = await failed_operation(session, alert)
            op = operations[alert.id]
            if op is None or (event.service, *op_here) != op:
                continue
            await _resolve(session, alert, event, op, {"recovery_route": p.get("url_path")})
            resolved += 1
    if resolved:
        await session.flush()
    return resolved


async def _resolve(session: AsyncSession, alert: Alert, event: Event, op: tuple[str, str, str],
                   extra: dict[str, Any]) -> None:
    """Resolve exactly this alert. Its correlated (child) alerts are not touched: each one names its own
    failed operation and is resolved only by a success of that operation (no cascade at any level)."""

    alert.state = "resolved"
    alert.ends_at = event.occurred_at
    recovery = {"recovery_event_id": str(event.id), "recovery_operation": f"{op[1]}:{op[2]}",
                "recovery_service": event.service,
                "recovery_resource_id": str(event.resource_id) if event.resource_id else None, **extra}
    alert.annotations = {**(alert.annotations or {}), **recovery}


def _tool_span_ok(event: Event) -> bool:
    p = event.payload or {}
    status = p.get("http_status")
    return (event.type == "span.ended" and p.get("span_kind") == "server" and bool(p.get("tool_name"))
            and isinstance(status, int) and 200 <= status < 400)


async def process_tool_recoveries(session: AsyncSession, events: list[Event]) -> int:
    """Per-tool recovery of R3 alerts raised by a tool's caller (ADR-0017, spec mcp-recovery-evidence).

    A caller (the support agent) reports ``tool.succeeded`` but serves no span naming the tool. Its R3
    alert for tool T resolves only when, after the alert started, the same service reports T succeeded
    *and* the same trace holds a 2xx/3xx server span naming T (the tool server's side of that call).
    Another tool, a ``/chat`` response, a health check, or a success with no linked server span never
    resolves it. Either half may arrive first; the pair is looked up in the stored trace.
    """

    traces = {e.trace_id for e in events if e.trace_id and (
        (e.type in TOOL_SUCCESS_TYPES and (e.payload or {}).get("tool_name")) or _tool_span_ok(e))}
    resolved = 0
    for trace_id in sorted(traces):
        rows = (await session.execute(select(Event).where(Event.trace_id == trace_id, or_(
            Event.type.in_(TOOL_SUCCESS_TYPES), Event.type == "span.ended")))).scalars().all()
        served: dict[str, Event] = {}
        for row in rows:
            if _tool_span_ok(row):
                served.setdefault(str(row.payload["tool_name"]), row)
        for success in sorted((r for r in rows if r.type in TOOL_SUCCESS_TYPES), key=lambda r: r.occurred_at):
            tool = str((success.payload or {}).get("tool_name") or "")
            span = served.get(tool)
            if not tool or not success.service or span is None or span.project_id != success.project_id:
                continue
            alerts = (await session.execute(
                select(Alert).where(Alert.project_id == success.project_id, Alert.rule_id == "R3",
                                    Alert.state == "firing", Alert.starts_at < success.occurred_at))).scalars().all()
            for alert in alerts:
                op = await failed_operation(session, alert)
                if op != (success.service, "tool", tool):
                    continue
                await _resolve(session, alert, success, op, {
                    "recovery_trace_id": trace_id, "recovery_linked_span_event_id": str(span.id),
                    "recovery_linked_service": span.service})
                resolved += 1
    return resolved


def _operation_of(payload: dict[str, Any]) -> tuple[str, str] | None:
    """The operation a span or failure event is about: an MCP tool call, else an HTTP route."""

    if payload.get("tool_name"):
        return ("tool", str(payload["tool_name"]))
    if payload.get("url_path"):
        return ("route", str(payload["url_path"]))
    return None


async def failed_operation(session: AsyncSession, alert: Alert) -> tuple[str, str, str] | None:
    """(service, kind, operation) named by the alert's source event (``event:<id>``), or None."""

    ref = alert.source_alert_id or ""
    if not ref.startswith("event:"):
        return None
    try:
        source = await session.get(Event, uuid.UUID(ref.removeprefix("event:")))
    except ValueError:
        return None
    op = _operation_of(source.payload or {}) if source is not None else None
    if source is None or op is None or not source.service:
        return None
    return (source.service, *op)


async def sweep_incident_recovery(session: AsyncSession, *, now: datetime | None = None) -> list[uuid.UUID]:
    """Vendored LayerTrace recovery gate per open incident."""

    from ghosttrace.db.models import PatchCandidate

    now = now or datetime.now(UTC)
    recovered: list[uuid.UUID] = []
    for incident in (await session.execute(select(Incident).where(Incident.state.in_(("open", "acknowledged"))))).scalars():
        if not await evaluate_recovery(session, incident, now=now):
            continue
        recovered.append(incident.id)
        applied = (await session.execute(select(PatchCandidate.id).where(
            PatchCandidate.incident_id == incident.id, PatchCandidate.status == "applied_to_lab"))).first()
        if incident.workflow_status == "awaiting_approval" and applied:
            await workflow.transition(session, incident, "resolved", actor_id="ghosttrace:recovery",
                                      reason="business success after the approved patch was applied to the lab; "
                                             "alerts resolved and stable, sources fresh",
                                      basis={"patch_id": str(applied[0])})
        elif incident.workflow_status == "detected":
            await workflow.transition(session, incident, "resolved", actor_id="ghosttrace:recovery",
                                      reason="recovered without a repair: alerts resolved by successes of their own "
                                             "operations; stable window passed, sources fresh",
                                      basis=await _recovery_basis(session, incident))
        elif incident.workflow_status == "investigating":
            await _resolve_investigation(session, incident)
    # The gate can pass before the apply job reports back: the business-success spans come from the
    # acceptance replays on the already-deployed patch, and the runner completes the job afterwards.
    # Such an incident is no longer open, so close its workflow once the patch is applied_to_lab.
    late = (await session.execute(select(Incident).where(Incident.state == "resolved",
                                                         Incident.workflow_status == "awaiting_approval"))).scalars()
    for incident in late:
        applied = (await session.execute(select(PatchCandidate.id).where(
            PatchCandidate.incident_id == incident.id, PatchCandidate.status == "applied_to_lab"))).first()
        if applied:
            await workflow.transition(session, incident, "resolved", actor_id="ghosttrace:recovery",
                                      reason="recovery gate passed (alerts resolved and stable, sources fresh) and the "
                                             "approved patch reached business_recovered in the lab",
                                      basis={"patch_id": str(applied[0])})
            recovered.append(incident.id)
    # Resolved by the gate while the workflow is investigating (GT-F002 run 4: a reopened incident recovered and its
    # workflow stayed "investigating"). Includes incidents the gate resolved before this sync existed.
    stuck = (await session.execute(select(Incident).where(Incident.state == "resolved",
                                                          Incident.workflow_status == "investigating"))).scalars()
    for incident in stuck:
        if await _resolve_investigation(session, incident):
            recovered.append(incident.id)
    return recovered


async def _recovery_basis(session: AsyncSession, incident: Incident) -> dict[str, Any]:
    """What closed each alert, and how long the incident lasted (an R12 from a deployment can be days old)."""

    alerts = (await session.execute(select(Alert).where(Alert.project_id == incident.project_id,
                                                        Alert.fingerprint == incident.fingerprint)
                                    .order_by(Alert.starts_at))).scalars().all()
    resolved_at = incident.resolved_at or datetime.now(UTC)
    return {"alerts": [{"alert_id": str(a.id), "rule_id": a.rule_id,
                        "recovery_event_id": (a.annotations or {}).get("recovery_event_id"),
                        "recovery_operation": (a.annotations or {}).get("recovery_operation"),
                        "ends_at": a.ends_at.isoformat() if a.ends_at else None} for a in alerts],
            "duration_seconds": int((resolved_at - incident.first_seen).total_seconds())}


async def _resolve_investigation(session: AsyncSession, incident: Incident) -> bool:
    """Close the workflow of an incident the recovery gate resolved while it was being investigated: reopened (same
    fingerprint fired again) or under diagnosis, recovered before any reproduction or patch.

    Only when the investigation began *before* the recovery. An investigation started on an incident that had
    already recovered (resolved -> investigating by an operator or a diagnosis) is left alone.
    """

    from ghosttrace.db.models import IncidentTransition

    await session.refresh(incident)  # the workflow may have moved in another session since it was loaded
    if incident.state != "resolved" or incident.resolved_at is None or incident.workflow_status != "investigating":
        return False
    entered = (await session.execute(select(IncidentTransition).where(IncidentTransition.incident_id == incident.id)
                                     .order_by(IncidentTransition.created_at.desc()).limit(1))).scalar_one_or_none()
    if entered is None or entered.to_status != "investigating" or entered.created_at > incident.resolved_at:
        return False
    reopened = entered.from_status == "resolved"
    await workflow.transition(
        session, incident, "resolved", actor_id="ghosttrace:recovery",
        reason=("recovered after it was reopened, before any reproduction or patch" if reopened else
                "recovered while under investigation, before any reproduction or patch")
        + "; alerts resolved and stable, sources fresh",
        basis={"resolved_at": incident.resolved_at.isoformat(), "investigating_since": entered.created_at.isoformat(),
               "reopened": reopened})
    return True


async def incident_post_processor(session: AsyncSession, project: Project, fresh: list[Event]) -> None:
    """Ingestion hook: recoveries first, then detection for settled traces."""

    await process_recoveries(session, fresh)
    trace_ids = {e.trace_id for e in fresh if e.trace_id}
    if not trace_ids and not any(_alertable(e) for e in fresh):
        return
    candidates = list((await session.execute(
        select(Event).where(Event.project_id == project.uuid, Event.type.in_(ALERTABLE.keys()),
                            Event.trace_id.in_(trace_ids))
    )).scalars().all()) if trace_ids else []
    candidates += [e for e in fresh if _alertable(e) and not e.trace_id]
    await detect_incidents(session, project, events=candidates)
