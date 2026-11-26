"""Read-only: R12 alert/incident state and R14 security review preconditions (B, 2026-11-26)."""
import asyncio
import json

from sqlalchemy import func, select, text

from ghosttrace.db.models import Alert, Event, Incident, IncidentTransition, LabExperiment, SecurityEvent
from ghosttrace.db.session import get_sessionmaker
from ghosttrace.incidents.detection import failed_operation


async def inc_by(s, prefix):
    return (await s.execute(select(Incident).where(text(f"CAST(incidents.id AS TEXT) LIKE '{prefix}%'")))).scalar_one()


async def main():
    async with get_sessionmaker()() as s:
        await s.execute(text("SET TRANSACTION READ ONLY"))
        out = {}
        inc = await inc_by(s, "e26ca776")
        alerts = (await s.execute(select(Alert).where(Alert.fingerprint == inc.fingerprint, Alert.project_id == inc.project_id))).scalars().all()
        out["R12"] = {"incident": {"id": str(inc.id), "state": inc.state, "workflow": inc.workflow_status, "category": inc.category,
                                   "row_version": inc.row_version, "first_seen": inc.first_seen.isoformat(), "last_seen": inc.last_seen.isoformat()},
                      "alerts": [{"id": str(a.id), "rule": a.rule_id, "state": a.state, "starts_at": a.starts_at.isoformat(),
                                  "failed": await failed_operation(s, a), "annotations": a.annotations} for a in alerts]}
        last = (await s.execute(select(Event).where(Event.service == "support-agent", Event.type == "span.ended",
                                                    Event.payload["url_path"].astext == "/health").order_by(Event.occurred_at.desc()).limit(3))).scalars().all()
        out["R12"]["recent_support_agent_health_spans"] = [{"at": e.occurred_at.isoformat(), "http": e.payload.get("http_status"),
                                                            "kind": e.payload.get("span_kind")} for e in last]
        live = (await s.execute(select(func.count(LabExperiment.id)).where(LabExperiment.status.notin_(["restored", "failed", "cancelled"])))).scalar_one()
        out["live_experiments"] = live
        out["R14"] = {}
        for prefix in ("383d4deb", "a8a4b4b3"):
            i = await inc_by(s, prefix)
            al = (await s.execute(select(Alert).where(Alert.fingerprint == i.fingerprint, Alert.project_id == i.project_id))).scalars().all()
            rows = []
            for a in al:
                src = None
                if (a.source_alert_id or "").startswith("event:"):
                    import uuid
                    src = await s.get(Event, uuid.UUID(a.source_alert_id.removeprefix("event:")))
                trace = src.trace_id if src else None
                tool = (src.payload or {}).get("tool_name") if src else None
                decisions = (await s.execute(select(SecurityEvent).where(SecurityEvent.trace_id == trace, SecurityEvent.tool_name == tool))).scalars().all() if trace else []
                rows.append({"alert": str(a.id), "rule": a.rule_id, "state": a.state, "starts_at": a.starts_at.isoformat(), "tool": tool, "trace_id": trace,
                             "source_event_type": src.type if src else None,
                             "decisions": [{"decision": d.decision, "executed": d.executed, "at": d.created_at.isoformat(), "source": d.source,
                                            "rule_id": d.rule_id} for d in decisions]})
            executed = (await s.execute(select(func.count(SecurityEvent.id)).where(SecurityEvent.tool_name == "export_customer_data",
                                                                                     SecurityEvent.executed.is_(True)))).scalar_one()
            trans = (await s.execute(select(IncidentTransition).where(IncidentTransition.incident_id == i.id).order_by(IncidentTransition.created_at))).scalars().all()
            out["R14"][prefix] = {"incident": {"id": str(i.id), "state": i.state, "workflow": i.workflow_status, "category": i.category,
                                               "row_version": i.row_version, "first_seen": i.first_seen.isoformat()},
                                  "alerts": rows, "export_customer_data_executed_ever": executed,
                                  "transitions": [(t.from_status, t.to_status, t.actor_id, t.created_at.isoformat()) for t in trans]}
        await s.rollback()
        print(json.dumps(out, default=str, ensure_ascii=False, indent=1))

asyncio.run(main())
