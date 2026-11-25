# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""How an incident's recovery is evidenced, and whose change it followed (spec incident-workflow-reconciliation).

Read-only. Two questions per resolved alert:

* **Evidence** — ``business``: the alert was resolved by a stored 2xx/3xx success of the very operation that
  failed, after it started (the rule ``process_recoveries`` applies today). ``health_check_legacy``: it was
  resolved by a ``/health`` success under the rule in force before ``fb2fdb0`` (any success of the instance);
  that is not evidence of business recovery. ``other``: anything else (e.g. a LayerTrace container rule).
* **Attribution** (business evidence only) — ``own_patch``: the success came during the lab apply of a patch of
  this incident; ``other_run``: during another incident's lab apply, or while another lab experiment ran;
  ``natural``: neither (the service recovered without any patch, e.g. after a verified restore).

Nothing here is stored; the console and the reconciliation plan compute it from the recorded rows.
"""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ghosttrace.db.models import Alert, Event, Incident, LabApply, LabExperiment, PatchCandidate

# The runner reports an apply when its job ends; the acceptance replays' success spans arrive a few seconds
# earlier (GT-F001 runs 6, 8, 9). A success up to this long after the report still belongs to the apply.
APPLY_REPORT_SLACK = timedelta(seconds=120)
TOOL_SUCCESS_TYPES = frozenset({"tool.succeeded", "tool.completed", "tool.recovered"})


@dataclass(frozen=True)
class AlertRecovery:
    alert_id: str
    rule_id: str
    state: str
    evidence: str  # business | health_check_legacy | other | open
    failed_operation: str | None
    recovery_operation: str | None
    recovery_event_id: str | None
    recovered_at: str | None
    attribution: str | None = None  # own_patch | other_run | natural (business evidence only)
    attribution_ref: dict[str, Any] = field(default_factory=dict)


def _operation_here(event: Event) -> tuple[str, str] | None:
    from ghosttrace.incidents.detection import _operation_of

    p = event.payload or {}
    if event.type == "span.ended":
        status = p.get("http_status")
        if p.get("span_kind") != "server" or not isinstance(status, int) or not 200 <= status < 400:
            return None
        return _operation_of(p)
    if event.type in TOOL_SUCCESS_TYPES and p.get("tool_name"):
        return ("tool", str(p["tool_name"]))
    return None


async def _event(session: AsyncSession, ref: object) -> Event | None:
    try:
        return await session.get(Event, uuid.UUID(str(ref))) if ref else None
    except ValueError:
        return None


def _apply_window(apply: LabApply) -> tuple[datetime, datetime]:
    reported = next((datetime.fromisoformat(h["at"]) for h in reversed(apply.history or [])
                     if isinstance(h, dict) and h.get("to") == "business_recovered" and h.get("at")), apply.updated_at)
    return apply.created_at, reported + APPLY_REPORT_SLACK


async def _attribution(session: AsyncSession, incident: Incident, at: datetime,
                       own_commits: set[str]) -> tuple[str, dict[str, Any]]:
    applies = (await session.execute(select(LabApply).where(LabApply.status == "business_recovered",
                                                            LabApply.created_at <= at))).scalars().all()
    hits = [a for a in applies if _apply_window(a)[0] <= at <= _apply_window(a)[1]]
    for apply in hits:
        patch = await session.get(PatchCandidate, apply.patch_id)
        if patch is not None and patch.incident_id == incident.id:
            return "own_patch", {"lab_apply_id": str(apply.id), "patch_id": str(patch.id)}
    if hits:
        apply = hits[0]
        patch = await session.get(PatchCandidate, apply.patch_id)
        return "other_run", {"kind": "lab_apply", "lab_apply_id": str(apply.id), "patch_id": str(apply.patch_id),
                             "incident_id": str(patch.incident_id) if patch else None}
    experiments = (await session.execute(select(LabExperiment).where(LabExperiment.created_at <= at))).scalars().all()
    for exp in experiments:
        ended = exp.ended_at
        if (ended is None or ended >= at) and str((exp.inject_result or {}).get("faulty_commit")) not in own_commits:
            return "other_run", {"kind": "lab_experiment", "experiment_id": str(exp.id), "scenario_id": exp.scenario_id}
    return "natural", {}


async def alert_recoveries(session: AsyncSession, incident: Incident) -> list[AlertRecovery]:
    from ghosttrace.incidents.detection import failed_operation

    own_commits = {c for c in (await session.execute(select(PatchCandidate.source_commit).where(
        PatchCandidate.incident_id == incident.id))).scalars()}
    alerts = (await session.execute(select(Alert).where(Alert.project_id == incident.project_id,
                                                        Alert.fingerprint == incident.fingerprint)
                                    .order_by(Alert.starts_at, Alert.id))).scalars().all()
    out: list[AlertRecovery] = []
    for alert in alerts:
        notes = alert.annotations or {}
        op = await failed_operation(session, alert)
        failed = f"{op[1]}:{op[2]}" if op else None
        base: dict[str, Any] = {"alert_id": str(alert.id), "rule_id": alert.rule_id, "state": alert.state, "failed_operation": failed,
                "recovery_operation": notes.get("recovery_operation"), "recovery_event_id": notes.get("recovery_event_id"),
                "recovered_at": alert.ends_at.isoformat() if alert.ends_at else None}
        if alert.state != "resolved":
            out.append(AlertRecovery(evidence="open", **base))
            continue
        event = await _event(session, notes.get("recovery_event_id"))
        here = _operation_here(event) if event is not None else None
        if (notes.get("recovery_operation") and event is not None and op is not None and here is not None
                and event.occurred_at > alert.starts_at and (event.service, *here) == op):
            kind, ref = await _attribution(session, incident, event.occurred_at, own_commits)
            out.append(AlertRecovery(evidence="business", attribution=kind, attribution_ref=ref, **base))
        elif (notes.get("recovery_route") == "/health" and not notes.get("recovery_operation")
              and op is not None and op[1:] != ("route", "/health")):
            out.append(AlertRecovery(evidence="health_check_legacy", **base))
        else:
            out.append(AlertRecovery(evidence="other", **base))
    return out


def summarize(items: list[AlertRecovery]) -> dict[str, Any]:
    """One label per incident: every alert must agree, otherwise ``mixed``."""

    kinds = {i.evidence for i in items}
    if not items:
        evidence = "none"
    elif "open" in kinds:
        evidence = "open"
    elif len(kinds) == 1:
        evidence = next(iter(kinds))
    else:
        evidence = "mixed"
    owners = {i.attribution for i in items if i.evidence == "business"}
    attribution = (next(iter(owners)) if len(owners) == 1 else "mixed") if evidence == "business" else None
    return {"evidence": evidence, "attribution": attribution, "alerts": [asdict(i) for i in items]}


async def recovery_summary(session: AsyncSession, incident: Incident) -> dict[str, Any]:
    return summarize(await alert_recoveries(session, incident))
