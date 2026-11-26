"""Read-only, part 3: caller (support-agent) alerts - linked success in the same trace (Event.trace_id column)."""
import asyncio
import json

from sqlalchemy import and_, select, text

from ghosttrace.db.models import Alert, Event
from ghosttrace.db.session import get_sessionmaker

CALLER = ["ccb85be0", "bbd2fa32", "2aba1854"]
SUCC = ["tool.succeeded", "tool.completed", "tool.recovered"]


async def main():
    async with get_sessionmaker()() as s:
        await s.execute(text("SET TRANSACTION READ ONLY"))
        out = {}
        rec = await s.get(Event, __import__("uuid").UUID("1c8ae048-7f56-4dfb-8b82-e28f07de1883"))
        out["closing_event_1c8ae048"] = {"type": rec.type, "service": rec.service, "occurred_at": rec.occurred_at.isoformat(),
                                         "trace_id": rec.trace_id, "span_kind": rec.payload.get("span_kind"),
                                         "http_status": rec.payload.get("http_status"), "tool_name": rec.payload.get("tool_name")}
        for prefix in CALLER:
            a = (await s.execute(select(Alert).where(text(f"CAST(alerts.id AS TEXT) LIKE '{prefix}%'")))).scalar_one()
            succ = (await s.execute(select(Event).where(and_(Event.type.in_(SUCC), Event.service == "support-agent",
                                                             Event.occurred_at > a.starts_at,
                                                             Event.payload["tool_name"].astext == "track_shipping"))
                                    .order_by(Event.occurred_at))).scalars().all()
            first_linked = None
            for e in succ:
                if not e.trace_id:
                    continue
                span = (await s.execute(select(Event).where(and_(Event.trace_id == e.trace_id, Event.type == "span.ended",
                                                                 Event.payload["span_kind"].astext == "server",
                                                                 Event.payload["tool_name"].astext == "track_shipping"))
                                        .limit(1))).scalar_one_or_none()
                if span is not None and isinstance(span.payload.get("http_status"), int) and 200 <= span.payload["http_status"] < 400:
                    first_linked = {"tool_succeeded": str(e.id), "at": e.occurred_at.isoformat(), "trace_id": e.trace_id,
                                    "server_span": str(span.id), "server_service": span.service, "http": span.payload["http_status"]}
                    break
            out[prefix] = {"starts_at": a.starts_at.isoformat(), "closed_at": a.ends_at.isoformat(),
                           "caller_successes_after_start": len(succ),
                           "first_caller_success": succ[0].occurred_at.isoformat() if succ else None,
                           "first_linked_caller_success": first_linked,
                           "closed_before_any_caller_success": bool(succ) and a.ends_at < succ[0].occurred_at}
        await s.rollback()
        print(json.dumps(out, default=str, ensure_ascii=False, indent=1))

asyncio.run(main())
