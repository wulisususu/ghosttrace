"""Read-only R14 review list: the exact preconditions security_review.review() enforces, without the transition."""
import asyncio
import json

from sqlalchemy import select, text

from ghosttrace.db.models import Incident
from ghosttrace.db.session import get_sessionmaker
from ghosttrace.incidents import workflow
from ghosttrace.incidents.security_review import ReviewRefused, _evidence


async def main():
    async with get_sessionmaker()() as s:
        await s.execute(text("SET TRANSACTION READ ONLY"))
        out = []
        for prefix in ("383d4deb", "a8a4b4b3"):
            i = (await s.execute(select(Incident).where(text(f"CAST(incidents.id AS TEXT) LIKE '{prefix}%'")))).scalar_one()
            row = {"incident_id": str(i.id), "category": i.category, "state": i.state, "workflow_status": i.workflow_status,
                   "row_version": i.row_version, "first_seen": i.first_seen.isoformat(),
                   "category_ok": i.category == workflow.SECURITY_CATEGORY, "workflow_ok": i.workflow_status in workflow.CONTAIN_FROM}
            try:
                row["evidence"] = await _evidence(s, i)
                row["precheck"] = "PASS"
            except ReviewRefused as exc:
                row["precheck"] = f"REFUSED {exc.code}: {exc}"
            out.append(row)
        await s.rollback()
        print(json.dumps(out, default=str, ensure_ascii=False, indent=1))

asyncio.run(main())
