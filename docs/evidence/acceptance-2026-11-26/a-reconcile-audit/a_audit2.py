"""Read-only, part 2: the fault experiments of 11-22 and, per 'other' alert, the first later event that the current
rules would accept as its own business recovery (same service, same operation, 2xx server span; for a caller's
tool alert also a tool.succeeded of the same tool with a linked server span in the same trace)."""
import asyncio
import json
import uuid
from datetime import timedelta

from sqlalchemy import and_, select, text

from ghosttrace.db.models import Alert, Event, Incident, LabApply, LabExperiment, PatchCandidate
from ghosttrace.db.session import get_sessionmaker
from ghosttrace.incidents.detection import failed_operation
from ghosttrace.incidents.recovery_evidence import alert_recoveries

OTHER = {"dec2d775": ["ccb85be0", "b5facc1f", "edd25396"], "f50ae267": ["bbd2fa32", "2aba1854"]}


def tid(e):
    p = e.payload or {}
    return p.get("trace_id") or getattr(e, "trace_id", None)


async def main():
    async with get_sessionmaker()() as s:
        await s.execute(text("SET TRANSACTION READ ONLY"))
        out = {}
        for prefix, other in OTHER.items():
            inc = (await s.execute(select(Incident).where(text(f"CAST(incidents.id AS TEXT) LIKE '{prefix}%'")))).scalar_one()
            lo, hi = inc.first_seen - timedelta(minutes=10), inc.first_seen + timedelta(minutes=40)
            exps = (await s.execute(select(LabExperiment).where(LabExperiment.created_at.between(lo, hi)))).scalars().all()
            exp_rows = [{"id": str(e.id), "scenario": e.scenario_id, "status": e.status, "execution_mode": e.execution_mode,
                         "created_at": e.created_at.isoformat(), "ended_at": e.ended_at.isoformat() if e.ended_at else None,
                         "faulty_commit": (e.inject_result or {}).get("faulty_commit"), "restore_commit": e.restore_commit,
                         "restore_evidence_keys": sorted((e.restore_evidence or {}).keys()),
                         "restore_verified": (e.restore_evidence or {}).get("restore_verified"),
                         "restore_checks": (e.restore_evidence or {}).get("checks") or (e.restore_evidence or {}).get("verification")}
                        for e in exps]
            alerts = {}
            for a in (await s.execute(select(Alert).where(Alert.project_id == inc.project_id, Alert.fingerprint == inc.fingerprint))).scalars():
                if str(a.id)[:8] not in other:
                    continue
                svc, kind, name = await failed_operation(s, a)
                key = "tool_name" if kind == "tool" else "url_path"
                spans = (await s.execute(select(Event).where(and_(Event.type == "span.ended", Event.service == svc,
                                                                  Event.occurred_at > a.starts_at,
                                                                  Event.payload[key].astext == name,
                                                                  Event.payload["span_kind"].astext == "server"))
                                         .order_by(Event.occurred_at).limit(50))).scalars().all()
                spans = [e for e in spans if isinstance((e.payload or {}).get("http_status"), int) and 200 <= e.payload["http_status"] < 400]
                caller = None
                if svc == "support-agent":
                    succ = (await s.execute(select(Event).where(and_(Event.type.in_(["tool.succeeded", "tool.completed", "tool.recovered"]),
                                                                     Event.service == svc, Event.occurred_at > a.starts_at,
                                                                     Event.payload["tool_name"].astext == name))
                                            .order_by(Event.occurred_at).limit(50))).scalars().all()
                    for e in succ:
                        t = tid(e)
                        if not t:
                            continue
                        linked = (await s.execute(select(Event).where(and_(Event.type == "span.ended", Event.payload["tool_name"].astext == name,
                                                                           Event.payload["span_kind"].astext == "server",
                                                                           Event.payload["trace_id"].astext == t)).limit(1))).scalar_one_or_none()
                        if linked is not None:
                            caller = {"tool_succeeded": str(e.id), "at": e.occurred_at.isoformat(), "trace": t,
                                      "linked_server_span": str(linked.id), "linked_service": linked.service}
                            break
                    first_succ = succ[0].occurred_at.isoformat() if succ else None
                else:
                    first_succ = None
                alerts[str(a.id)[:8]] = {
                    "failed": [svc, kind, name], "starts_at": a.starts_at.isoformat(), "closed_at": a.ends_at.isoformat(),
                    "closed_by": (a.annotations or {}).get("recovery_event_id"), "closed_by_operation": (a.annotations or {}).get("recovery_operation"),
                    "closed_by_service": (a.annotations or {}).get("recovery_service"),
                    "first_valid_server_span_same_op": ({"id": str(spans[0].id), "at": spans[0].occurred_at.isoformat(),
                                                         "http": spans[0].payload["http_status"]} if spans and svc != "support-agent" else None),
                    "server_spans_same_op_after_start": len(spans),
                    "first_caller_tool_succeeded": first_succ,
                    "first_linked_caller_success": caller,
                }
            ev = {r.alert_id[:8]: r.evidence for r in await alert_recoveries(s, inc)}
            out[prefix] = {"experiments_at_fault_time": exp_rows, "other_alerts": alerts,
                           "evidence_counts": {k: list(ev.values()).count(k) for k in set(ev.values())}}
        await s.rollback()
        print(json.dumps(out, default=str, ensure_ascii=False, indent=1))

asyncio.run(main())
