# SPDX-License-Identifier: Apache-2.0
# Provenance: original
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ghosttrace.api import idempotency
from ghosttrace.api.auth import Principal, require_role
from ghosttrace.api.errors import api_error
from ghosttrace.config import get_settings
from ghosttrace.db.models import LabExperiment, Runner, Target
from ghosttrace.db.session import get_session
from ghosttrace.lab.experiments import LabError, max_ttl, restore_experiment, start_experiment
from ghosttrace.projects import ensure_default_target
from ghosttrace.reproduction.scenarios import load_scenarios

router = APIRouter(prefix="/api/v1/lab", tags=["lab"])


class ExperimentIn(BaseModel):
    scenario_id: str = Field(pattern=r"^GT-F\d{3}$")
    target_id: uuid.UUID | None = None
    ttl_seconds: int | None = Field(default=None, ge=10, le=7200)


class ExperimentOut(BaseModel):
    id: uuid.UUID
    target_id: uuid.UUID
    scenario_id: str
    target_ref: dict[str, Any]
    baseline_state: dict[str, Any]
    ttl_seconds: int
    deadline: datetime
    status: str
    execution_mode: str
    created_by: str
    inject_result: dict[str, Any]
    restore_evidence: dict[str, Any]
    inject_job_id: uuid.UUID | None
    restore_job_id: uuid.UUID | None
    failure_reason: str | None
    created_at: datetime
    ended_at: datetime | None
    # Saga (ADR-0016): the worker step job, where needs_attention stopped, the restore commit
    # and the transition history.
    step_job_id: uuid.UUID | None
    attention_from: str | None
    restore_commit: str | None
    restore_reason: str | None
    history: list[dict[str, Any]]


def experiment_out(e: LabExperiment) -> ExperimentOut:
    return ExperimentOut(**{k: getattr(e, k) for k in ExperimentOut.model_fields})


@router.get("/scenarios")
async def scenarios(
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("viewer"))],
) -> list[dict[str, Any]]:
    runners = (await session.execute(select(Runner).where(Runner.status == "online"))).scalars().all()
    real = any(r.executor_kind == "docker" for r in runners)
    out = []
    for s in load_scenarios().values():
        blockers = []
        if not get_settings().lab_enabled:
            blockers.append("LAB_ENABLED is false")
        if not runners:
            blockers.append("no lab runner online")
        if s.requires_real_model:
            blockers.append("requires a real model-driven agent")
        out.append({"id": s.id, "title": s.title, "service": s.service, "kind": s.kind,
                    "default_ttl_seconds": s.ttl_seconds, "max_ttl_seconds": max_ttl(s),
                    "ready": not blockers, "blockers": blockers,
                    "execution": "real" if real else ("simulated" if runners else "unavailable")})
    return out


@router.post("/experiments", status_code=202)
async def create_experiment(
    body: ExperimentIn,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("operator"))],
) -> JSONResponse:
    key = idempotency.require_key(request)
    digest = idempotency.digest(body.model_dump(mode="json"))
    replay = await idempotency.replay(session, key=key, actor_id=principal.actor_id, request=request, body_digest=digest)
    if replay:
        return JSONResponse(status_code=replay[0], content=replay[1])
    target = await session.get(Target, body.target_id) if body.target_id else await ensure_default_target(session)
    if target is None or target.project_id != principal.project_id:
        raise api_error(404, "not_found", "target not found")
    try:
        exp = await start_experiment(session, target, body.scenario_id, actor_id=principal.actor_id,
                                     project_id=principal.project_id, ttl_seconds=body.ttl_seconds,
                                     idempotency_key=f"{principal.actor_id}:{key}")
    except LabError as exc:
        raise api_error(exc.status, exc.code, str(exc)) from exc
    # job_id is the saga's first worker step; the runner inject job is created by that step (ADR-0016).
    content = {"job_id": str(exp.step_job_id), "status": exp.status, "resource_id": str(exp.id),
               "deadline": exp.deadline.isoformat()}
    await idempotency.remember(session, key=key, actor_id=principal.actor_id, request=request, body_digest=digest,
                               status=202, response=content)
    return JSONResponse(status_code=202, content=content)


@router.get("/experiments", response_model=list[ExperimentOut])
async def list_experiments(
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("viewer"))],
) -> list[ExperimentOut]:
    rows = (await session.execute(select(LabExperiment).order_by(LabExperiment.created_at.desc()).limit(100))).scalars().all()
    return [experiment_out(e) for e in rows]


@router.get("/experiments/{experiment_id}", response_model=ExperimentOut)
async def get_experiment(
    experiment_id: uuid.UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("viewer"))],
) -> ExperimentOut:
    e = await session.get(LabExperiment, experiment_id)
    if e is None:
        raise api_error(404, "not_found", "experiment not found")
    return experiment_out(e)


@router.post("/experiments/{experiment_id}/restore", response_model=ExperimentOut)
async def restore(
    experiment_id: uuid.UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("operator"))],
) -> ExperimentOut:
    e = await session.get(LabExperiment, experiment_id)
    if e is None:
        raise api_error(404, "not_found", "experiment not found")
    return experiment_out(await restore_experiment(session, e, actor_id=principal.actor_id,
                                                   project_id=principal.project_id))
