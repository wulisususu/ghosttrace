"""Read-only evidence audit of dec2d775 / f50ae267 (owner decision (b), 2026-11-26). Runs in the api container."""
import asyncio
import json
import uuid

from sqlalchemy import select, text

from ghosttrace.db.models import Alert, Event, Incident, IncidentTransition, LabApply, LabExperiment, PatchCandidate
from ghosttrace.db.session import get_sessionmaker
from ghosttrace.incidents.detection import failed_operation
from ghosttrace.incidents.recovery_evidence import _operation_here, alert_recoveries

TARGETS = ("dec2d775", "f50ae267")


def ev(e):
    if e is None:
        return None
    p = e.payload or {}
    return {"id": str(e.id), "type": e.type, "service": e.service, "occurred_at": e.occurred_at.isoformat(),
            "trace_id": p.get("trace_id") or (e.correlation or {}).get("trace_id") if hasattr(e, "correlation") else p.get("trace_id"),
            "span_kind": p.get("span_kind"), "http_status": p.get("http_status"), "tool_name": p.get("tool_name"),
            "url_path": p.get("url_path"), "operation_here": _operation_here(e)}


async def main():
    async with get_sessionmaker()() as s:
        await s.execute(text("SET TRANSACTION READ ONLY"))
        out = {}
        for prefix in TARGETS:
            inc = (await s.execute(select(Incident).where(text(f"CAST(incidents.id AS TEXT) LIKE '{prefix}%'")))).scalar_one()
            rec = {r.alert_id: r for r in await alert_recoveries(s, inc)}
            alerts = (await s.execute(select(Alert).where(Alert.project_id == inc.project_id, Alert.fingerprint == inc.fingerprint)
                                      .order_by(Alert.starts_at, Alert.id))).scalars().all()
            rows = []
            for a in alerts:
                src = None
                if (a.source_alert_id or "").startswith("event:"):
                    src = await s.get(Event, uuid.UUID(a.source_alert_id.removeprefix("event:")))
                notes = a.annotations or {}
                recev = await s.get(Event, uuid.UUID(notes["recovery_event_id"])) if notes.get("recovery_event_id") else None
                linked = None
                for k in ("linked_span_event_id", "recovery_linked_event_id", "linked_event_id"):
                    if notes.get(k):
                        linked = await s.get(Event, uuid.UUID(notes[k]))
                op = await failed_operation(s, a)
                rows.append({"alert_id": str(a.id), "rule": a.rule_id, "state": a.state, "parent": str(a.parent_alert_id) if a.parent_alert_id else None,
                             "starts_at": a.starts_at.isoformat(), "ends_at": a.ends_at.isoformat() if a.ends_at else None,
                             "failed": list(op) if op else None, "source_event": ev(src),
                             "annotations": {k: v for k, v in notes.items() if k.startswith("recovery") or k in ("event_type", "linked_span_event_id")},
                             "recovery_event": ev(recev), "linked_event": ev(linked),
                             "evidence": rec[str(a.id)].evidence})
            win_lo = min(a.starts_at for a in alerts)
            win_hi = max(a.ends_at for a in alerts if a.ends_at)
            exps = (await s.execute(select(LabExperiment).where(LabExperiment.created_at <= win_hi).order_by(LabExperiment.created_at.desc()).limit(6))).scalars().all()
            applies = (await s.execute(select(LabApply).where(LabApply.created_at <= win_hi).order_by(LabApply.created_at.desc()).limit(4))).scalars().all()
            patches = (await s.execute(select(PatchCandidate).where(PatchCandidate.incident_id == inc.id))).scalars().all()
            trans = (await s.execute(select(IncidentTransition).where(IncidentTransition.incident_id == inc.id).order_by(IncidentTransition.created_at))).scalars().all()
            out[prefix] = {
                "incident": {"id": str(inc.id), "state": inc.state, "workflow": inc.workflow_status, "category": inc.category,
                             "first_seen": inc.first_seen.isoformat(), "resolved_at": inc.resolved_at.isoformat() if inc.resolved_at else None},
                "alerts": rows,
                "experiments_near": [{"id": str(e.id), "scenario": e.scenario_id, "status": e.status, "created_at": e.created_at.isoformat(),
                                      "ended_at": e.ended_at.isoformat() if e.ended_at else None,
                                      "restore_verified": (e.restore_evidence or {}).get("restore_verified"),
                                      "restore_attested": bool((e.restore_evidence or {}).get("attestation") or (e.restore_evidence or {}).get("attested"))}
                                     for e in exps],
                "lab_applies_near": [{"id": str(x.id), "patch_id": str(x.patch_id), "status": x.status, "created_at": x.created_at.isoformat(),
                                      "updated_at": x.updated_at.isoformat()} for x in applies],
                "patches": [{"id": str(p.id), "version": p.version, "status": p.status} for p in patches],
                "transitions": [{"from": t.from_status, "to": t.to_status, "actor": t.actor_id, "at": t.created_at.isoformat()} for t in trans],
            }
        await s.rollback()
        print(json.dumps(out, default=str, ensure_ascii=False, indent=1))

asyncio.run(main())
