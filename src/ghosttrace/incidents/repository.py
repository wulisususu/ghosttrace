# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Incident queries: list/filter/paginate, detail, timeline (IncidentRepository port)."""

from __future__ import annotations

import builtins
import uuid
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ghosttrace.api.deps import decode_cursor_safe, encode_cursor
from ghosttrace.db.models import (
    Alert,
    Approval,
    AuditEvent,
    Diagnosis,
    Event,
    Incident,
    IncidentTransition,
    LabApply,
    PatchCandidate,
    Reproduction,
    Resource,
    SecurityEvent,
    SourceStatus,
    VerificationRun,
)
from ghosttrace.incidents import workflow
from ghosttrace.ingestion.sources import prd_state


class SqlIncidentRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, incident_id: uuid.UUID) -> Incident | None:
        return await self.session.get(Incident, incident_id)

    async def list(self, *, project_id: uuid.UUID, filters: Mapping[str, Any], limit: int,
                   cursor: str | None) -> tuple[builtins.list[Incident], str | None]:
        query = select(Incident).where(Incident.project_id == project_id)
        for column in ("severity", "state", "workflow_status", "category"):
            if filters.get(column):
                query = query.where(getattr(Incident, column) == filters[column])
        if filters.get("trace_id"):
            query = query.where(Incident.trace_id == filters["trace_id"])
        if filters.get("since"):
            query = query.where(Incident.last_seen >= filters["since"])
        if filters.get("q"):
            like = f"%{filters['q']}%"
            query = query.where(or_(Incident.title.ilike(like), Incident.category.ilike(like),
                                    Incident.trace_id.ilike(like), Incident.task_id.ilike(like)))
        decoded = decode_cursor_safe(cursor)
        if decoded:
            ts = datetime.fromisoformat(decoded[0])
            query = query.where(or_(Incident.last_seen < ts,
                                    and_(Incident.last_seen == ts, Incident.id < uuid.UUID(decoded[1]))))
        rows = list((await self.session.execute(
            query.order_by(Incident.last_seen.desc(), Incident.id.desc()).limit(limit + 1))).scalars())
        next_cursor = encode_cursor(rows[limit - 1].last_seen.isoformat(), str(rows[limit - 1].id)) if len(rows) > limit else None
        return rows[:limit], next_cursor

    async def transition(self, incident_id: uuid.UUID, to_status: str, *, actor_id: str, reason: str,
                         basis: Mapping[str, Any] | None = None, expected_version: int | None = None) -> Incident:
        incident = await self.get(incident_id)
        if incident is None:
            raise KeyError(str(incident_id))
        return await workflow.transition(self.session, incident, to_status, actor_id=actor_id, reason=reason,
                                         basis=basis, expected_version=expected_version)

    async def reliability(self) -> dict[str, Any]:
        rows = (await self.session.execute(select(SourceStatus))).scalars().all()
        states = [prd_state(r.state) for r in rows]
        return {
            "sources": len(rows),
            "worst_state": next((s for s in ("disconnected", "stale", "degraded", "connected") if s in states), "unsupported"),
            "data_gaps": sum(len(r.data_gaps or []) for r in rows),
            "unresolved_identities": sum(r.unresolved_count or 0 for r in rows),
        }

    async def symptom_resource(self, incident: Incident) -> dict[str, Any] | None:
        alert = (await self.session.execute(
            select(Alert).where(Alert.project_id == incident.project_id, Alert.fingerprint == incident.fingerprint,
                                Alert.resource_id.is_not(None)).order_by(Alert.starts_at).limit(1)
        )).scalar_one_or_none()
        if alert is None or alert.resource_id is None:
            return None
        res = await self.session.get(Resource, alert.resource_id)
        if res is None:
            return None
        return {"id": str(res.id), "kind": res.kind, "source_id": res.source_id, "display_name": res.display_name,
                "first_seen": res.first_seen.isoformat(), "attributes": res.attributes}

    async def alerts(self, incident: Incident) -> builtins.list[dict[str, Any]]:
        rows = (await self.session.execute(
            select(Alert).where(Alert.project_id == incident.project_id, Alert.fingerprint == incident.fingerprint)
            .order_by(Alert.starts_at))).scalars().all()
        return [{"id": str(a.id), "rule_id": a.rule_id, "state": a.state, "severity": a.severity,
                 "starts_at": a.starts_at.isoformat(), "ends_at": a.ends_at.isoformat() if a.ends_at else None,
                 "resource_id": str(a.resource_id) if a.resource_id else a.annotations.get("resource_id"),
                 "event": a.source_alert_id, "correlated": bool(a.parent_alert_id),
                 "annotations": a.annotations} for a in rows]

    async def transitions(self, incident_id: uuid.UUID) -> builtins.list[dict[str, Any]]:
        rows = (await self.session.execute(select(IncidentTransition).where(
            IncidentTransition.incident_id == incident_id).order_by(IncidentTransition.created_at))).scalars().all()
        return [{"from": t.from_status, "to": t.to_status, "actor_id": t.actor_id, "reason": t.reason,
                 "basis": t.basis, "at": t.created_at.isoformat()} for t in rows]

    async def timeline(self, incident: Incident) -> builtins.list[dict[str, Any]]:
        items: builtins.list[dict[str, Any]] = []
        if incident.trace_id:
            for e in (await self.session.execute(select(Event).where(Event.trace_id == incident.trace_id)
                                                 .order_by(Event.occurred_at))).scalars():
                if e.type == "span.ended" and e.severity != "error":
                    continue
                items.append({"at": e.occurred_at, "kind": e.type, "title": _event_title(e), "source": e.source,
                              "source_type": e.source_type, "ref": f"event:{e.id}",
                              "detail": {k: v for k, v in (e.payload or {}).items() if k in (
                                  "http_status", "exception_type", "tool_name", "error_class", "url_path",
                                  "span_name", "decision", "rule_id")}})
        for a in await self.alerts(incident):
            items.append({"at": datetime.fromisoformat(a["starts_at"]), "kind": "alert", "title": f"Alert {a['rule_id']} ({a['state']})",
                          "source": "ghosttrace:detector", "ref": a["event"], "detail": {"correlated": a["correlated"]}})
        for t in await self.transitions(incident.id):
            items.append({"at": datetime.fromisoformat(t["at"]), "kind": "transition", "title": f"{t['from']} → {t['to']}",
                          "source": t["actor_id"], "detail": {"reason": t["reason"]}})
        for d in (await self.session.execute(select(Diagnosis).where(Diagnosis.incident_id == incident.id))).scalars():
            items.append({"at": d.created_at, "kind": "diagnosis", "title": f"Diagnosis rev {d.revision}: {d.assessment}",
                          "source": d.generated_by, "ref": f"diagnosis:{d.id}", "detail": {"category": d.category}})
        for r in (await self.session.execute(select(Reproduction).where(Reproduction.incident_id == incident.id))).scalars():
            items.append({"at": r.created_at, "kind": "reproduction", "title": f"Reproduction {r.result} ({r.execution_mode})",
                          "source": r.created_by, "source_type": r.mode, "ref": f"reproduction:{r.id}"})
        for p in (await self.session.execute(select(PatchCandidate).where(PatchCandidate.incident_id == incident.id))).scalars():
            items.append({"at": p.created_at, "kind": "patch", "title": f"Patch v{p.version} {p.status}",
                          "source": str(p.model_provenance.get("generated_by", "unknown")), "ref": f"patch:{p.id}"})
            for v in (await self.session.execute(select(VerificationRun).where(VerificationRun.patch_id == p.id))).scalars():
                items.append({"at": v.created_at, "kind": "verification", "title": f"Verification {v.result} ({v.execution_mode})",
                              "source": "ghosttrace:verifier", "ref": f"verification:{v.id}"})
            items.extend(await self._approval_audit(p.id))
        if incident.trace_id:
            for s in (await self.session.execute(select(SecurityEvent).where(SecurityEvent.trace_id == incident.trace_id))).scalars():
                items.append({"at": s.created_at, "kind": "security", "title": f"{s.decision.upper()} {s.tool_name}",
                              "source": s.source, "ref": f"security:{s.id}", "detail": {"executed": s.executed, "rule_id": s.rule_id}})
        items.sort(key=lambda i: i["at"])
        return items


    async def _approval_audit(self, patch_id: uuid.UUID) -> builtins.list[dict[str, Any]]:
        """Approval decisions and Lab apply steps of one patch, straight from the hash-chained audit log."""

        approval_ids = [str(i) for i in (await self.session.execute(
            select(Approval.id).where(Approval.patch_id == patch_id))).scalars()]
        apply_ids = [str(i) for i in (await self.session.execute(
            select(LabApply.id).where(LabApply.patch_id == patch_id))).scalars()]
        on_patch = and_(AuditEvent.entity_type == "patch", AuditEvent.entity_id == str(patch_id),
                        or_(*(AuditEvent.action.startswith(p) for p in _PATCH_APPROVAL_ACTIONS)))
        clauses = [on_patch]
        if approval_ids:
            clauses.append(and_(AuditEvent.entity_type == "approval", AuditEvent.entity_id.in_(approval_ids)))
        if apply_ids:
            clauses.append(and_(AuditEvent.entity_type == "lab_apply", AuditEvent.entity_id.in_(apply_ids)))
        rows = (await self.session.execute(select(AuditEvent).where(or_(*clauses)).order_by(AuditEvent.seq))).scalars()
        return [{"at": a.created_at, "kind": "lab_apply" if a.entity_type == "lab_apply" or a.action.startswith("patch.appl")
                 else "approval", "title": _audit_title(a), "source": a.actor_id, "ref": f"audit:{a.seq}",
                 "detail": {"action": a.action, "decision": a.decision,
                            **{k: (a.details or {})[k] for k in ("patch_digest", "expires_at") if k in (a.details or {})}}}
                for a in rows]


_PATCH_APPROVAL_ACTIONS = ("approval.", "patch.apply", "patch.applied", "patch.rejected")


def _audit_title(a: AuditEvent) -> str:
    details = a.details or {}
    if a.entity_type == "lab_apply":
        return f"Lab apply {details.get('from', '?')} → {a.decision}"
    if a.action in ("approval.approved", "approval.rejected"):
        return f"Patch v{details.get('patch_version', '?')} {a.decision} by {a.actor_id}"
    return a.action.replace("_", " ")


def _event_title(e: Event) -> str:
    p = e.payload or {}
    if e.type == "exception.recorded":
        return f"{p.get('exception_type')} in {p.get('span_name') or e.service}"
    if e.type in ("http.request.failed", "http.unavailable"):
        return f"HTTP {p.get('http_status')} {p.get('http_method') or ''} {p.get('url_path') or ''}".strip()
    if e.type == "tool.failed":
        return f"Tool {p.get('tool_name')} failed ({p.get('error_class')})"
    if e.type.startswith("task."):
        return f"Task {e.type.split('.', 1)[1]}"
    if e.type.startswith("security."):
        return f"Security {p.get('decision', 'blocked')} {p.get('tool_name')}"
    return e.type
