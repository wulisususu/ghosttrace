# SPDX-License-Identifier: Apache-2.0
# Provenance: original
from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ghosttrace.api import idempotency
from ghosttrace.api.auth import Principal, require_role
from ghosttrace.api.deps import WriteSession
from ghosttrace.api.errors import api_error
from ghosttrace.api.routers.incidents import _incident
from ghosttrace.db.models import Diagnosis, Incident
from ghosttrace.db.session import get_session
from ghosttrace.jobs import queue
from ghosttrace.projects import project_uuid

router = APIRouter(prefix="/api/v1", tags=["diagnoses"])


class DiagnosisRequest(BaseModel):
    use_llm: bool = True
    force: bool = False


class DiagnosisOut(BaseModel):
    id: uuid.UUID
    incident_id: uuid.UUID
    revision: int
    assessment: str
    category: str | None
    generated_by: str
    status: str
    hypotheses: list[dict[str, Any]]
    candidates: list[dict[str, Any]]
    supporting_evidence_ids: list[uuid.UUID]
    contradicting_evidence_ids: list[uuid.UUID]
    missing_evidence: list[str]
    observed_impact: dict[str, Any]
    potential_impact: dict[str, Any]
    rule_versions: dict[str, Any]
    time_confidence: str
    context_truncated: bool
    window_start: Any
    window_end: Any
    llm: dict[str, Any]
    summary: str | None
    created_at: Any


def diagnosis_out(d: Diagnosis) -> DiagnosisOut:
    return DiagnosisOut(
        id=d.id, incident_id=d.incident_id, revision=d.revision, assessment=d.assessment, category=d.category,
        generated_by=d.generated_by, status=d.status, hypotheses=d.hypotheses, candidates=d.candidates,
        supporting_evidence_ids=d.supporting_evidence_ids, contradicting_evidence_ids=d.contradicting_evidence_ids,
        missing_evidence=[str(m) for m in d.missing_evidence], observed_impact=d.observed_impact,
        potential_impact=d.potential_impact, rule_versions=d.rule_versions, time_confidence=d.time_confidence,
        context_truncated=d.context_truncated, window_start=d.window_start, window_end=d.window_end,
        llm=d.llm, summary=d.summary, created_at=d.created_at,
    )


@router.post("/incidents/{incident_id}/diagnoses", status_code=202)
async def request_diagnosis(
    incident_id: uuid.UUID,
    request: Request,
    session: WriteSession,
    principal: Annotated[Principal, Depends(require_role("operator"))],
    body: DiagnosisRequest | None = None,
) -> JSONResponse:
    body = body or DiagnosisRequest()
    key = idempotency.require_key(request)
    digest = idempotency.digest({"incident": str(incident_id), **body.model_dump()})
    replay = await idempotency.replay(session, key=key, actor_id=principal.actor_id, request=request, body_digest=digest)
    if replay:
        return JSONResponse(status_code=replay[0], content=replay[1])
    incident = await _incident(session, principal, incident_id)
    job, _ = await queue.enqueue(session, kind="diagnosis.run", executor="worker", owner_id=principal.actor_id,
                                 project_id=principal.project_id, target_id=incident.target_id,
                                 payload={"incident_id": str(incident.id), **body.model_dump()},
                                 idempotency_key=f"{principal.actor_id}:{key}", timeout_seconds=300)
    content = {"job_id": str(job.id), "status": job.status, "resource_id": str(incident.id)}
    await idempotency.remember(session, key=key, actor_id=principal.actor_id, request=request, body_digest=digest,
                               status=202, response=content)
    return JSONResponse(status_code=202, content=content)


@router.get("/incidents/{incident_id}/diagnoses", response_model=list[DiagnosisOut])
async def list_diagnoses(
    incident_id: uuid.UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("viewer"))],
) -> list[DiagnosisOut]:
    incident = await _incident(session, principal, incident_id)
    rows = (await session.execute(select(Diagnosis).where(Diagnosis.incident_id == incident.id)
                                  .order_by(Diagnosis.revision.desc()))).scalars().all()
    return [diagnosis_out(r) for r in rows]


@router.get("/diagnoses/{diagnosis_id}", response_model=DiagnosisOut)
async def get_diagnosis(
    diagnosis_id: uuid.UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("viewer"))],
) -> DiagnosisOut:
    d = await session.get(Diagnosis, diagnosis_id)
    if d is None:
        raise api_error(404, "not_found", "diagnosis not found")
    incident = await session.get(Incident, d.incident_id)
    if incident is None or incident.project_id != await project_uuid(session, principal.project_id):
        raise api_error(404, "not_found", "diagnosis not found")
    return diagnosis_out(d)
