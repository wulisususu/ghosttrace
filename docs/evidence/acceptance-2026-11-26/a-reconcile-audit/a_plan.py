import asyncio
import json

from sqlalchemy import text

from ghosttrace.config import get_settings
from ghosttrace.db.session import get_sessionmaker
from ghosttrace.incidents.reconciliation import build_plan
from ghosttrace.projects import project_uuid


async def main():
    async with get_sessionmaker()() as s:
        await s.execute(text("SET TRANSACTION READ ONLY"))  # nothing in this transaction can write
        pid = await project_uuid(s, get_settings().ghosttrace_default_project)
        plan = await build_plan(s, project_id=pid)
        print(json.dumps(plan.as_dict(), default=str, ensure_ascii=False, indent=1))
        await s.rollback()

asyncio.run(main())
