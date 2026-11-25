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
        if filters.get("kind") == "security":
            query = query.where(Incident.category.like("security.%"))
        elif filters.get("kind") == "business":
            query = query.where(or_(Incident.category.is_(None), ~Incident.category.like("security.%")))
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
        from ghosttrace.incidents.detection import (  # detection imports this module's package
            _operation_of,
            failed_operation,
        )

        async def evidence(ref: object) -> dict[str, Any] | None:
            """The stored event an alert's recovery cites, as recorded (not the alert's own annotations)."""
            try:
                ev = await self.session.get(Event, uuid.UUID(str(ref))) if ref else None
            except ValueError:
                ev = None
            if ev is None:
                return None
            p = ev.payload or {}
            op = _operation_of(p)
            return {"event_id": str(ev.id), "type": ev.type, "service": ev.service, "trace_id": ev.trace_id,
                    "occurred_at": ev.occurred_at.isoformat(), "operation": f"{op[0]}:{op[1]}" if op else None,
                    "span_kind": p.get("span_kind"), "http_status": p.get("http_status")}

        rows = (await self.session.execute(
            select(Alert).where(Alert.project_id == incident.project_id, Alert.fingerprint == incident.fingerprint)
            .order_by(Alert.starts_at))).scalars().all()
        out = []
        for a in rows:
            op = await failed_operation(self.session, a)  # the operation whose success recovers it (R9 / ADR-0017)
            out.append({"id": str(a.id), "rule_id": a.rule_id, "state": a.state, "severity": a.severity,
                        "starts_at": a.starts_at.isoformat(), "ends_at": a.ends_at.isoformat() if a.ends_at else None,
                        "resource_id": str(a.resource_id) if a.resource_id else a.annotations.get("resource_id"),
                        "event": a.source_alert_id, "correlated": bool(a.parent_alert_id),
                        "failed_service": op[0] if op else None, "failed_operation": f"{op[1]}:{op[2]}" if op else None,
                        "recovery_evidence": None if a.state != "resolved" else {
                            "event": await evidence((a.annotations or {}).get("recovery_event_id")),
                            "linked_span": await evidence((a.annotations or {}).get("recovery_linked_span_event_id"))},
                        "annotations": a.annotations})
        return out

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
        for a in await self.alerts(incident):  # the alert row's own recorded times, never its current state
            items.append({"at": datetime.fromisoformat(a["starts_at"]), "kind": "alert", "title": f"Alert {a['rule_id']} fired",
                          "source": "ghosttrace:detector", "ref": a["event"], "detail": {"correlated": a["correlated"]}})
            if a["ends_at"]:
                notes = a["annotations"] or {}
                by = notes.get("recovery_route") or notes.get("recovery_operation")
                items.append({"at": datetime.fromisoformat(a["ends_at"]), "kind": "alert",
                              "title": f"Alert {a['rule_id']} resolved" + (f" (success on {by})" if by else ""),
                              "source": "ghosttrace:detector", "ref": a["event"],
                              "detail": {"correlated": a["correlated"], "recovered_by": by,
                                         "recovery_event": notes.get("recovery_event_id")}})
        items.extend(await self._audit_items(incident))
        if incident.trace_id:
            for s in (await self.session.execute(select(SecurityEvent).where(SecurityEvent.trace_id == incident.trace_id))).scalars():
                items.append({"at": s.created_at, "kind": "security", "title": f"{s.decision.upper()} {s.tool_name}",
                              "source": s.source, "ref": f"security:{s.id}", "detail": {"executed": s.executed, "rule_id": s.rule_id}})
        items.sort(key=lambda i: i["at"])
        return items


    async def _audit_items(self, incident: Incident) -> builtins.list[dict[str, Any]]:
        """GhostTrace's own lifecycle, straight from the hash-chained audit log: every item is one
        ``audit_events`` row and shows the state recorded in it, never the object's current state."""

        async def ids(query: Any) -> builtins.list[str]:
            found: builtins.list[Any] = list((await self.session.execute(query)).scalars())
            return [str(i) for i in found]

        patch_ids = await ids(select(PatchCandidate.id).where(PatchCandidate.incident_id == incident.id))
        entities: dict[str, builtins.list[str]] = {
            "incident": [str(incident.id)],
            "diagnosis": await ids(select(Diagnosis.id).where(Diagnosis.incident_id == incident.id)),
            "reproduction": await ids(select(Reproduction.id).where(Reproduction.incident_id == incident.id)),
            "patch": patch_ids,
        }
        if patch_ids:
            pids = [uuid.UUID(i) for i in patch_ids]
            entities["verification"] = await ids(select(VerificationRun.id).where(VerificationRun.patch_id.in_(pids)))
            entities["approval"] = await ids(select(Approval.id).where(Approval.patch_id.in_(pids)))
            entities["lab_apply"] = await ids(select(LabApply.id).where(LabApply.patch_id.in_(pids)))
        clauses = [and_(AuditEvent.entity_type == kind, AuditEvent.entity_id.in_(values))
                   for kind, values in entities.items() if values]
        rows = (await self.session.execute(select(AuditEvent).where(or_(*clauses)).order_by(AuditEvent.seq))).scalars()
        out = []
        for a in rows:
            details = a.details or {}
            detail = {"action": a.action, "decision": a.decision, "entity": f"{a.entity_type}:{a.entity_id}",
                      **{k: details[k] for k in _AUDIT_DETAIL_KEYS if k in details}}
            out.append({"at": a.created_at, "kind": _audit_kind(a), "title": _audit_title(a), "source": a.actor_id,
                        "ref": f"audit:{a.seq}", "detail": detail})
        return out


_AUDIT_DETAIL_KEYS = ("patch_digest", "expires_at", "reason", "execution_mode", "agreement", "llm_status", "assessment",
                      "revision")


def _audit_kind(a: AuditEvent) -> str:
    if a.entity_type == "incident":
        return "transition"
    if a.entity_type == "lab_apply" or a.action.startswith("patch.appl"):
        return "lab_apply"
    if a.action.startswith("approval."):
        return "approval"
    return a.entity_type


def _audit_title(a: AuditEvent) -> str:
    details = a.details or {}
    mode = f" ({details['execution_mode']})" if details.get("execution_mode") else ""
    if a.action == "incident.detected":
        return "none → detected"
    if a.action == "incident.transition":
        return f"{details.get('from', '?')} → {details.get('to', a.decision)}"
    if a.action == "diagnosis.created":
        return f"Diagnosis rev {details.get('revision', '?')}: rule evidence {a.decision}"
    if a.action == "diagnosis.llm_fused":
        return f"LLM root cause: {details.get('agreement') or details.get('llm_status')} (rule evidence {details.get('assessment')})"
    if a.action == "patch.created":
        return f"Patch v{details.get('version', '?')} {a.decision}"
    if a.action in ("reproduction.completed", "verification.completed"):
        return f"{a.entity_type.capitalize()} {a.decision}{mode}"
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
