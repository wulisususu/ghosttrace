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
from ghosttrace.api.errors import api_error
from ghosttrace.api.routers.incidents import _incident
from ghosttrace.approval import service as approvals
from ghosttrace.db.models import Diagnosis, Incident, PatchCandidate
from ghosttrace.db.session import get_session
from ghosttrace.jobs import queue
from ghosttrace.projects import project_uuid
from ghosttrace.rca.llm import llm_provider
from ghosttrace.repair.generator import PatchRefused, submit_manual_patch

router = APIRouter(prefix="/api/v1", tags=["patches"])


class PatchOut(BaseModel):
    id: uuid.UUID
    diagnosis_id: uuid.UUID
    incident_id: uuid.UUID
    target_id: uuid.UUID
    version: int
    parent_patch_id: uuid.UUID | None
    source_commit: str
    diff_digest: str
    diff_text: str
    files: list[str]
    stats: dict[str, Any]
    risk: dict[str, Any]
    risk_level: str
    status: str
    model_provenance: dict[str, Any]
    prompt_version: str
    rationale: str | None
    row_version: int
    created_at: Any
    updated_at: Any
    baseline_state: dict[str, Any] | None = None  # R11: filled by the detail and incident list reads


class ManualPatchIn(BaseModel):
    diff: str = Field(min_length=10, max_length=200_000)
    rationale: str = Field(min_length=3, max_length=2000)


class RejectIn(BaseModel):
    reason: str = Field(min_length=3, max_length=2000)
    expected_version: int


def patch_out(p: PatchCandidate, baseline_state: dict[str, Any] | None = None) -> PatchOut:
    return PatchOut(**{k: getattr(p, k) for k in PatchOut.model_fields if k != "baseline_state"},
                    baseline_state=baseline_state)


async def _diagnosis(session: AsyncSession, principal: Principal, diagnosis_id: uuid.UUID) -> Diagnosis:
    d = await session.get(Diagnosis, diagnosis_id)
    incident = await session.get(Incident, d.incident_id) if d else None
    if d is None or incident is None or incident.project_id != await project_uuid(session, principal.project_id):
        raise api_error(404, "not_found", "diagnosis not found")
    return d


async def _patch(session: AsyncSession, principal: Principal, patch_id: uuid.UUID) -> PatchCandidate:
    p = await session.get(PatchCandidate, patch_id)
    incident = await session.get(Incident, p.incident_id) if p else None
    if p is None or incident is None or incident.project_id != await project_uuid(session, principal.project_id):
        raise api_error(404, "not_found", "patch not found")
    return p


@router.post("/diagnoses/{diagnosis_id}/patches", status_code=202)
async def request_patch(
    diagnosis_id: uuid.UUID,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("operator"))],
) -> JSONResponse:
    key = idempotency.require_key(request)
    digest = idempotency.digest({"diagnosis": str(diagnosis_id)})
    replay = await idempotency.replay(session, key=key, actor_id=principal.actor_id, request=request, body_digest=digest)
    if replay:
        return JSONResponse(status_code=replay[0], content=replay[1])
    d = await _diagnosis(session, principal, diagnosis_id)
    if d.assessment not in ("supported", "partial"):
        raise api_error(409, "insufficient_evidence", f"diagnosis is {d.assessment}; no patch without a supported root cause")
    if not llm_provider().available("patch"):
        raise api_error(409, "model_unavailable", "no model configured for patch generation; submit a reviewed patch manually")
    job, _ = await queue.enqueue(session, kind="patch.generate", executor="worker", owner_id=principal.actor_id,
                                 project_id=principal.project_id, payload={"diagnosis_id": str(d.id)},
                                 idempotency_key=f"{principal.actor_id}:{key}", timeout_seconds=600, max_attempts=1)
    content = {"job_id": str(job.id), "status": job.status, "resource_id": str(d.id)}
    await idempotency.remember(session, key=key, actor_id=principal.actor_id, request=request, body_digest=digest,
                               status=202, response=content)
    return JSONResponse(status_code=202, content=content)


@router.post("/diagnoses/{diagnosis_id}/patches/manual", response_model=PatchOut, status_code=201)
async def manual_patch(
    diagnosis_id: uuid.UUID,
    body: ManualPatchIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("operator"))],
) -> PatchOut:
    d = await _diagnosis(session, principal, diagnosis_id)
    try:
        patch = await submit_manual_patch(session, d, body.diff, actor_id=principal.actor_id, rationale=body.rationale)
    except PatchRefused as exc:
        raise api_error(409, exc.code, str(exc)) from exc
    return patch_out(patch)


@router.get("/patches/{patch_id}", response_model=PatchOut)
async def get_patch(
    patch_id: uuid.UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("viewer"))],
) -> PatchOut:
    p = await _patch(session, principal, patch_id)
    return patch_out(p, await approvals.lab_baseline(session, p))


@router.get("/incidents/{incident_id}/patches", response_model=list[PatchOut])
async def list_patches(
    incident_id: uuid.UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("viewer"))],
) -> list[PatchOut]:
    incident = await _incident(session, principal, incident_id)
    rows = (await session.execute(select(PatchCandidate).where(PatchCandidate.incident_id == incident.id)
                                  .order_by(PatchCandidate.created_at.desc()))).scalars().all()
    states: dict[str, dict[str, Any]] = {}  # one lab read per baseline commit
    out = []
    for p in rows:
        if p.source_commit not in states:
            states[p.source_commit] = await approvals.lab_baseline(session, p)
        out.append(patch_out(p, states[p.source_commit]))
    return out


@router.post("/patches/{patch_id}/reject", response_model=PatchOut)
async def reject_patch(
    patch_id: uuid.UUID,
    body: RejectIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("operator"))],
) -> PatchOut:
    p = await _patch(session, principal, patch_id)
    try:
        p = await approvals.reject_patch(session, p, actor_id=principal.actor_id, reason=body.reason,
                                         expected_version=body.expected_version)
    except approvals.ApprovalError as exc:
        raise api_error(exc.status, exc.code, str(exc)) from exc
    return patch_out(p)
