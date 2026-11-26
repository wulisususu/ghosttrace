# SPDX-License-Identifier: Apache-2.0
# Provenance: original
from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ghosttrace.api import idempotency
from ghosttrace.api.auth import Principal, require_role
from ghosttrace.api.deps import WriteSession
from ghosttrace.api.errors import api_error
from ghosttrace.api.routers.incidents import _incident
from ghosttrace.config import get_settings
from ghosttrace.db.models import Diagnosis, FaultSample, Incident, Reproduction
from ghosttrace.db.session import get_session
from ghosttrace.projects import project_uuid
from ghosttrace.reproduction.manifest import ManifestError
from ghosttrace.reproduction.service import create_reproduction

router = APIRouter(prefix="/api/v1", tags=["reproductions"])


class ReproductionRequest(BaseModel):
    diagnosis_id: uuid.UUID | None = None
    runs: int = Field(default=3, ge=1, le=10)


class ReproductionOut(BaseModel):
    id: uuid.UUID
    incident_id: uuid.UUID
    diagnosis_id: uuid.UUID | None
    fault_sample_id: uuid.UUID | None
    manifest: dict[str, Any]
    manifest_digest: str
    mode: str
    execution_mode: str
    source_commit: str
    environment_digest: str | None
    status: str
    result: str
    runs: list[dict[str, Any]]
    steps: list[str]
    job_id: uuid.UUID | None
    created_by: str
    created_at: Any
    completed_at: Any


def repro_out(r: Reproduction) -> ReproductionOut:
    return ReproductionOut(**{k: getattr(r, k) for k in ReproductionOut.model_fields})


@router.post("/incidents/{incident_id}/reproductions", status_code=202)
async def request_reproduction(
    incident_id: uuid.UUID,
    request: Request,
    session: WriteSession,
    principal: Annotated[Principal, Depends(require_role("operator"))],
    body: ReproductionRequest | None = None,
) -> JSONResponse:
    body = body or ReproductionRequest()
    if not get_settings().lab_enabled:
        raise api_error(409, "lab_disabled", "LAB_ENABLED is false; reproductions need the lab")
    key = idempotency.require_key(request)
    digest = idempotency.digest({"incident": str(incident_id), **body.model_dump(mode="json")})
    replay = await idempotency.replay(session, key=key, actor_id=principal.actor_id, request=request, body_digest=digest)
    if replay:
        return JSONResponse(status_code=replay[0], content=replay[1])
    incident = await _incident(session, principal, incident_id)
    query = select(Diagnosis).where(Diagnosis.incident_id == incident.id)
    if body.diagnosis_id:
        query = query.where(Diagnosis.id == body.diagnosis_id)
    diagnosis = (await session.execute(query.order_by(Diagnosis.revision.desc()).limit(1))).scalar_one_or_none()
    if diagnosis is None:
        raise api_error(409, "diagnosis_required", "run a diagnosis before reproducing")
    try:
        repro = await create_reproduction(session, incident, diagnosis, actor_id=principal.actor_id,
                                          project_id=principal.project_id, runs=body.runs,
                                          idempotency_key=f"{principal.actor_id}:{key}")
    except ManifestError as exc:
        raise api_error(409, "manifest_unavailable", str(exc)) from exc
    except PermissionError as exc:
        raise api_error(403, "not_lab_target", str(exc)) from exc
    content = {"job_id": str(repro.job_id), "status": "queued", "resource_id": str(repro.id)}
    await idempotency.remember(session, key=key, actor_id=principal.actor_id, request=request, body_digest=digest,
                               status=202, response=content)
    return JSONResponse(status_code=202, content=content)


@router.get("/incidents/{incident_id}/reproductions", response_model=list[ReproductionOut])
async def list_reproductions(
    incident_id: uuid.UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("viewer"))],
) -> list[ReproductionOut]:
    incident = await _incident(session, principal, incident_id)
    rows = (await session.execute(select(Reproduction).where(Reproduction.incident_id == incident.id)
                                  .order_by(Reproduction.created_at.desc()))).scalars().all()
    return [repro_out(r) for r in rows]


@router.get("/reproductions/{reproduction_id}", response_model=ReproductionOut)
async def get_reproduction(
    reproduction_id: uuid.UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("viewer"))],
) -> ReproductionOut:
    repro = await session.get(Reproduction, reproduction_id)
    incident = await session.get(Incident, repro.incident_id) if repro else None
    if repro is None or incident is None or incident.project_id != await project_uuid(session, principal.project_id):
        raise api_error(404, "not_found", "reproduction not found")
    return repro_out(repro)


@router.get("/fault-samples")
async def list_fault_samples(
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("viewer"))],
) -> list[dict[str, Any]]:
    rows = (await session.execute(select(FaultSample).order_by(FaultSample.created_at.desc()).limit(100))).scalars().all()
    return [{"id": str(s.id), "incident_id": str(s.incident_id) if s.incident_id else None, "name": s.name,
             "scenario_id": s.scenario_id, "trace_id": s.trace_id, "input": s.input_snapshot,
             "snapshot_digest": s.snapshot_digest, "failure_signature": s.failure_signature,
             "source_type": s.source_type, "created_by": s.created_by, "created_at": s.created_at.isoformat()}
            for s in rows]
