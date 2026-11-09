# SPDX-License-Identifier: Apache-2.0
# Provenance: original
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ghosttrace.api import idempotency
from ghosttrace.api.auth import Principal, require_role
from ghosttrace.api.errors import api_error
from ghosttrace.api.routers.patches import _patch
from ghosttrace.approval import lab_apply
from ghosttrace.approval import service as approvals
from ghosttrace.db.models import Approval, LabApply, Target
from ghosttrace.db.session import get_session

router = APIRouter(prefix="/api/v1", tags=["approvals"])


class DecisionIn(BaseModel):
    decision: Literal["approved", "rejected"]
    comment: str | None = Field(default=None, max_length=2000)
    patch_digest: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    patch_version: int = Field(ge=1)
    duration: Literal["15m", "1h"] = "15m"


class ApprovalOut(BaseModel):
    id: uuid.UUID
    patch_id: uuid.UUID
    target_id: uuid.UUID
    verification_id: uuid.UUID | None
    actor_id: str
    decision: str
    scope: str
    baseline_sha: str
    patch_digest: str
    patch_version: int
    comment: str | None
    expires_at: datetime
    status: str
    consumed_at: datetime | None
    consumed_by_job: uuid.UUID | None
    created_at: datetime


def approval_out(a: Approval) -> ApprovalOut:
    return ApprovalOut(**{k: getattr(a, k) for k in ApprovalOut.model_fields})


@router.post("/patches/{patch_id}/approvals", response_model=ApprovalOut, status_code=201)
async def decide(
    patch_id: uuid.UUID,
    body: DecisionIn,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("approver"))],
) -> JSONResponse:
    key = idempotency.require_key(request)
    digest = idempotency.digest({"patch": str(patch_id), **body.model_dump()})
    replay = await idempotency.replay(session, key=key, actor_id=principal.actor_id, request=request, body_digest=digest)
    if replay:
        return JSONResponse(status_code=replay[0], content=replay[1])
    patch = await _patch(session, principal, patch_id)
    try:
        approval = await approvals.decide(session, patch, actor_id=principal.actor_id, roles=principal.roles,
                                          decision=body.decision, comment=body.comment,
                                          expected_patch_digest=body.patch_digest, expected_version=body.patch_version,
                                          duration=body.duration)
    except approvals.ApprovalError as exc:
        raise api_error(exc.status, exc.code, str(exc)) from exc
    content = approval_out(approval).model_dump(mode="json")
    await idempotency.remember(session, key=key, actor_id=principal.actor_id, request=request, body_digest=digest,
                               status=201, response=content)
    return JSONResponse(status_code=201, content=content)


@router.get("/patches/{patch_id}/approvals", response_model=list[ApprovalOut])
async def list_approvals(
    patch_id: uuid.UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("viewer"))],
) -> list[ApprovalOut]:
    patch = await _patch(session, principal, patch_id)
    rows = (await session.execute(select(Approval).where(Approval.patch_id == patch.id)
                                  .order_by(Approval.created_at.desc()))).scalars().all()
    return [approval_out(a) for a in rows]


@router.post("/approvals/{approval_id}/cancel", response_model=ApprovalOut)
async def cancel_approval(
    approval_id: uuid.UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("approver"))],
) -> ApprovalOut:
    approval = await session.get(Approval, approval_id)
    if approval is None:
        raise api_error(404, "not_found", "approval not found")
    await _patch(session, principal, approval.patch_id)
    try:
        return approval_out(await approvals.cancel(session, approval, actor_id=principal.actor_id))
    except approvals.ApprovalError as exc:
        raise api_error(exc.status, exc.code, str(exc)) from exc


@router.post("/patches/{patch_id}/apply-to-lab", status_code=202)
async def apply_to_lab(
    patch_id: uuid.UUID,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("approver"))],
) -> JSONResponse:
    key = idempotency.require_key(request)
    digest = idempotency.digest({"apply": str(patch_id)})
    replay = await idempotency.replay(session, key=key, actor_id=principal.actor_id, request=request, body_digest=digest)
    if replay:
        return JSONResponse(status_code=replay[0], content=replay[1])
    patch = await _patch(session, principal, patch_id)
    try:
        approval, apply, job_id = await approvals.apply_to_lab(session, patch, actor_id=principal.actor_id,
                                                               roles=principal.roles, project_id=principal.project_id)
    except approvals.ApprovalError as exc:
        await session.commit()  # keep revocation/expiry bookkeeping even when refusing
        raise api_error(exc.status, exc.code, str(exc)) from exc
    # job_id is the saga's first worker step; the lab commit and the runner job follow from it (ADR-0013).
    content = {"job_id": str(job_id), "status": "queued", "resource_id": str(apply.id), "apply_id": str(apply.id),
               "approval_id": str(approval.id), "scope": "lab only"}
    await idempotency.remember(session, key=key, actor_id=principal.actor_id, request=request, body_digest=digest,
                               status=202, response=content)
    return JSONResponse(status_code=202, content=content)


class LabApplyOut(BaseModel):
    id: uuid.UUID
    patch_id: uuid.UUID
    approval_id: uuid.UUID
    target_id: uuid.UUID
    actor_id: str
    baseline_sha: str
    patch_digest: str
    status: str
    attention_from: str | None
    applied_commit: str | None
    rollback_commit: str | None
    runner_job_id: uuid.UUID | None
    step_job_id: uuid.UUID | None
    step_attempts: int
    steps_scheduled: int
    last_error: dict[str, Any]
    history: list[dict[str, Any]]
    row_version: int
    created_at: datetime
    updated_at: datetime
    acceptance: dict[str, Any] = Field(default_factory=dict,
                                       description="per-stage acceptance evidence and recovery report (ADR-0014)")
    lab: dict[str, Any] | None = Field(default=None, description="live lab HEAD compared with the recorded state")


def lab_apply_out(row: LabApply, lab: dict[str, Any] | None = None) -> LabApplyOut:
    return LabApplyOut(**{k: getattr(row, k) for k in LabApplyOut.model_fields if k != "lab"}, lab=lab)


async def _lab_apply(session: AsyncSession, principal: Principal, apply_id: uuid.UUID) -> LabApply:
    row = await session.get(LabApply, apply_id)
    if row is None:
        raise api_error(404, "not_found", "lab apply not found")
    await _patch(session, principal, row.patch_id)  # project scope
    return row


@router.get("/patches/{patch_id}/lab-applies", response_model=list[LabApplyOut])
async def list_lab_applies(
    patch_id: uuid.UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("viewer"))],
) -> list[LabApplyOut]:
    patch = await _patch(session, principal, patch_id)
    rows = (await session.execute(select(LabApply).where(LabApply.patch_id == patch.id)
                                  .order_by(LabApply.created_at.desc()))).scalars().all()
    return [lab_apply_out(r) for r in rows]


@router.get("/lab-applies/{apply_id}", response_model=LabApplyOut)
async def get_lab_apply(
    apply_id: uuid.UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("viewer"))],
) -> LabApplyOut:
    row = await _lab_apply(session, principal, apply_id)
    return lab_apply_out(row, lab_apply.inspect_lab(row, await session.get(Target, row.target_id)))


@router.post("/lab-applies/{apply_id}/reconcile", response_model=LabApplyOut)
async def reconcile_lab_apply(
    apply_id: uuid.UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("approver"))],
) -> LabApplyOut:
    """Re-drive an apply out of needs_attention after the lab repository was fixed by hand."""

    await _lab_apply(session, principal, apply_id)
    try:
        row = await lab_apply.retry(session, apply_id, actor_id=principal.actor_id)
    except lab_apply.LabApplyError as exc:
        raise api_error(exc.status, exc.code, str(exc)) from exc
    return lab_apply_out(row)
