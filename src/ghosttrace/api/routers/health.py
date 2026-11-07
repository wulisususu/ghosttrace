# SPDX-License-Identifier: Apache-2.0
# Provenance: original
from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import text

from ghosttrace import __version__
from ghosttrace.db.session import get_sessionmaker

router = APIRouter(tags=["health"])


@router.get("/health/live")
async def live() -> dict[str, str]:
    return {"status": "live"}


@router.get("/health/ready")
async def ready() -> JSONResponse:
    checks: dict[str, str] = {}
    try:
        async with get_sessionmaker()() as session:
            await session.execute(text("SELECT 1"))
            revision = (await session.execute(text("SELECT version_num FROM alembic_version"))).scalar_one_or_none()
        checks["database"] = "ok"
        checks["schema"] = "ok" if revision else "missing"
    except Exception:
        checks["database"] = "unavailable"
    ok = all(v == "ok" for v in checks.values())
    return JSONResponse(status_code=200 if ok else 503,
                        content={"status": "ready" if ok else "not_ready", "checks": checks, "version": __version__})
