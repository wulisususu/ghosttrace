# SPDX-License-Identifier: Apache-2.0
# Provenance: original
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ghosttrace.api import idempotency
from ghosttrace.api.auth import Principal, require_role
from ghosttrace.api.errors import api_error
from ghosttrace.api.routers.patches import _patch
from ghosttrace.approval import service as approvals
from ghosttrace.db.models import Approval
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
        approval, job_id = await approvals.apply_to_lab(session, patch, actor_id=principal.actor_id,
                                                        roles=principal.roles, project_id=principal.project_id)
    except approvals.ApprovalError as exc:
        await session.commit()  # keep revocation/expiry bookkeeping even when refusing
        raise api_error(exc.status, exc.code, str(exc)) from exc
    content = {"job_id": str(job_id), "status": "queued", "resource_id": str(approval.id), "scope": "lab only"}
    await idempotency.remember(session, key=key, actor_id=principal.actor_id, request=request, body_digest=digest,
                               status=202, response=content)
    return JSONResponse(status_code=202, content=content)
