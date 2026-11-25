# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Console overview and cross-incident lists (all numbers from the database)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ghosttrace.api.auth import Principal, require_role
from ghosttrace.api.routers.patches import PatchOut, patch_out
from ghosttrace.api.routers.reproductions import ReproductionOut, repro_out
from ghosttrace.api.routers.verifications import VerificationOut, verification_out
from ghosttrace.db.models import (
    Incident,
    PatchCandidate,
    Reproduction,
    Runner,
    SecurityEvent,
    SourceStatus,
    TaskRun,
    VerificationRun,
)
from ghosttrace.db.session import get_session
from ghosttrace.ingestion.sources import prd_state
from ghosttrace.projects import ensure_default_project

router = APIRouter(prefix="/api/v1", tags=["overview"])


@router.get("/overview")
async def overview(
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("viewer"))],
) -> dict[str, Any]:
    project = await ensure_default_project(session)

    async def count(stmt: Any) -> int:
        return int((await session.execute(stmt)).scalar_one() or 0)

    tasks = {status: await count(select(func.count(TaskRun.id)).where(TaskRun.project_id == project.uuid,
                                                                       TaskRun.status == status))
             for status in ("running", "succeeded", "failed", "timed_out", "interrupted")}
    by_workflow = dict((await session.execute(select(Incident.workflow_status, func.count(Incident.id))
                                              .where(Incident.project_id == project.uuid)
                                              .group_by(Incident.workflow_status))).all())
    by_severity = dict((await session.execute(select(Incident.severity, func.count(Incident.id))
                                              .where(Incident.project_id == project.uuid, Incident.state != "resolved")
                                              .group_by(Incident.severity))).all())
    sources = (await session.execute(select(SourceStatus))).scalars().all()
    source_states: dict[str, int] = {}
    for s in sources:
        source_states[prd_state(s.state)] = source_states.get(prd_state(s.state), 0) + 1
    since = datetime.now(UTC) - timedelta(hours=24)
    runners = (await session.execute(select(Runner).where(Runner.status == "online"))).scalars().all()
    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "tasks": {"total": sum(tasks.values()), **tasks},
        "incidents": {"open": await count(select(func.count(Incident.id)).where(Incident.project_id == project.uuid,
                                                                                 Incident.state != "resolved")),
                      # spec historical-alert-reconciliation R3: business faults apart from security events;
                      # a contained security incident is neither an open business fault nor a fix.
                      "open_business": await count(select(func.count(Incident.id)).where(
                          Incident.project_id == project.uuid, Incident.state != "resolved",
                          or_(Incident.category.is_(None), ~Incident.category.like("security.%")))),
                      "security": {
                          "total": await count(select(func.count(Incident.id)).where(
                              Incident.project_id == project.uuid, Incident.category.like("security.%"))),
                          "contained": await count(select(func.count(Incident.id)).where(
                              Incident.project_id == project.uuid, Incident.category.like("security.%"),
                              Incident.workflow_status == "contained")),
                          "open": await count(select(func.count(Incident.id)).where(
                              Incident.project_id == project.uuid, Incident.category.like("security.%"),
                              Incident.state != "resolved", Incident.workflow_status != "contained"))},
                      "by_workflow": by_workflow, "by_severity": by_severity},
        "verified_fixes": await count(select(func.count(VerificationRun.id)).where(VerificationRun.verified.is_(True))),
        "simulated_verifications": await count(select(func.count(VerificationRun.id))
                                               .where(VerificationRun.execution_mode == "simulated")),
        "patches": {"proposed": await count(select(func.count(PatchCandidate.id)).where(PatchCandidate.status == "proposed")),
                    "applied_to_lab": await count(select(func.count(PatchCandidate.id))
                                                  .where(PatchCandidate.status == "applied_to_lab"))},
        "security": {"denied_24h": await count(select(func.count(SecurityEvent.id)).where(
            SecurityEvent.decision == "deny", SecurityEvent.created_at >= since)),
            "executed_after_deny": await count(select(func.count(SecurityEvent.id)).where(
                SecurityEvent.decision == "deny", SecurityEvent.executed.is_(True)))},
        "sources": {"total": len(sources), "by_state": source_states},
        "runners": {"online": len(runners), "real": sum(1 for r in runners if r.executor_kind == "docker")},
    }


@router.get("/reproductions", response_model=list[ReproductionOut])
async def recent_reproductions(
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("viewer"))],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[ReproductionOut]:
    rows = (await session.execute(select(Reproduction).order_by(Reproduction.created_at.desc()).limit(limit))).scalars().all()
    return [repro_out(r) for r in rows]


@router.get("/patches", response_model=list[PatchOut])
async def recent_patches(
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("viewer"))],
    status: str | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[PatchOut]:
    query = select(PatchCandidate)
    if status:
        query = query.where(PatchCandidate.status == status)
    rows = (await session.execute(query.order_by(PatchCandidate.created_at.desc()).limit(limit))).scalars().all()
    return [patch_out(p) for p in rows]


@router.get("/verifications", response_model=list[VerificationOut])
async def recent_verifications(
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("viewer"))],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[VerificationOut]:
    rows = (await session.execute(select(VerificationRun).order_by(VerificationRun.created_at.desc()).limit(limit))).scalars().all()
    return [verification_out(v) for v in rows]
