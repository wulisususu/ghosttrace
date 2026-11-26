"""Read-only check of the owner's R14 security reviews (2026-11-26): incidents, transitions, audit rows, chain."""
import asyncio
import json
from sqlalchemy import func, select, text
from ghosttrace.audit import chain
from ghosttrace.db.models import Alert, AuditEvent, Incident, IncidentTransition, LabExperiment, SecurityEvent
from ghosttrace.db.session import get_sessionmaker


async def main():
    async with get_sessionmaker()() as s:
        await s.execute(text("SET TRANSACTION READ ONLY"))
        out = {"incidents": {}}
        for prefix in ("383d4deb", "a8a4b4b3"):
            i = (await s.execute(select(Incident).where(text(f"CAST(incidents.id AS TEXT) LIKE '{prefix}%'")))).scalar_one()
            al = (await s.execute(select(Alert).where(Alert.fingerprint == i.fingerprint, Alert.project_id == i.project_id)
                                  .order_by(Alert.starts_at))).scalars().all()
            tr = (await s.execute(select(IncidentTransition).where(IncidentTransition.incident_id == i.id)
                                  .order_by(IncidentTransition.created_at))).scalars().all()
            au = (await s.execute(select(AuditEvent).where(AuditEvent.entity_id == str(i.id)).order_by(AuditEvent.seq))).scalars().all()
            out["incidents"][prefix] = {
                "id": str(i.id), "category": i.category, "state": i.state, "workflow_status": i.workflow_status,
                "row_version": i.row_version, "acknowledged_by": i.acknowledged_by,
                "acknowledged_at": i.acknowledged_at.isoformat() if i.acknowledged_at else None,
                "alert_count": i.alert_count,
                "alerts": [{"id": str(a.id), "rule": a.rule_id, "state": a.state, "starts_at": a.starts_at.isoformat()} for a in al],
                "transitions": [{"from": t.from_status, "to": t.to_status, "actor": t.actor_id, "at": t.created_at.isoformat(),
                                 "reason": t.reason, "basis": t.basis} for t in tr],
                "audit": [{"seq": a.seq, "actor": a.actor_id, "action": a.action, "decision": a.decision,
                           "at": a.created_at.isoformat(), "details": a.details} for a in au if a.seq > 2109],
            }
        out["audit_after_2109"] = [{"seq": a.seq, "actor": a.actor_id, "action": a.action, "entity": a.entity_id[:8],
                                    "decision": a.decision, "at": a.created_at.isoformat()}
                                   for a in (await s.execute(select(AuditEvent).where(AuditEvent.seq > 2109)
                                                             .order_by(AuditEvent.seq))).scalars().all()]
        out["export_customer_data_executed_ever"] = (await s.execute(select(func.count(SecurityEvent.id)).where(
            SecurityEvent.tool_name == "export_customer_data", SecurityEvent.executed.is_(True)))).scalar_one()
        out["experiments_by_status"] = dict((await s.execute(select(LabExperiment.status, func.count(LabExperiment.id))
                                                             .group_by(LabExperiment.status))).all())
        out["integrity"] = await chain.verify(s)
        await s.rollback()
        print(json.dumps(out, default=str, ensure_ascii=False, indent=1))


asyncio.run(main())
