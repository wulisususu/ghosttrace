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
from ghosttrace.api.routers.patches import _patch
from ghosttrace.config import get_settings
from ghosttrace.db.models import Incident, PatchCandidate, VerificationRun
from ghosttrace.db.session import get_session
from ghosttrace.projects import project_uuid
from ghosttrace.verification.service import VerificationRefused, create_verification

router = APIRouter(prefix="/api/v1", tags=["verifications"])


class VerificationOut(BaseModel):
    id: uuid.UUID
    patch_id: uuid.UUID
    reproduction_id: uuid.UUID | None
    status: str
    result: str
    execution_mode: str
    verified: bool
    before: dict[str, Any]
    after: dict[str, Any]
    regressions: dict[str, Any]
    side_effects: dict[str, Any]
    report: dict[str, Any]
    environment_digest: str | None
    job_id: uuid.UUID | None
    reasons: list[str]
    started_at: Any
    ended_at: Any
    created_at: Any


def verification_out(v: VerificationRun) -> VerificationOut:
    return VerificationOut(**{k: getattr(v, k) for k in VerificationOut.model_fields})


@router.post("/patches/{patch_id}/verifications", status_code=202)
async def request_verification(
    patch_id: uuid.UUID,
    request: Request,
    session: WriteSession,
    principal: Annotated[Principal, Depends(require_role("operator"))],
) -> JSONResponse:
    if not get_settings().lab_enabled:
        raise api_error(409, "lab_disabled", "LAB_ENABLED is false; verification needs the lab")
    key = idempotency.require_key(request)
    digest = idempotency.digest({"patch": str(patch_id)})
    replay = await idempotency.replay(session, key=key, actor_id=principal.actor_id, request=request, body_digest=digest)
    if replay:
        return JSONResponse(status_code=replay[0], content=replay[1])
    patch = await _patch(session, principal, patch_id)
    try:
        run = await create_verification(session, patch, actor_id=principal.actor_id, project_id=principal.project_id,
                                        idempotency_key=f"{principal.actor_id}:{key}")
    except VerificationRefused as exc:
        raise api_error(409, exc.code, str(exc)) from exc
    content = {"job_id": str(run.job_id), "status": "queued", "resource_id": str(run.id)}
    await idempotency.remember(session, key=key, actor_id=principal.actor_id, request=request, body_digest=digest,
                               status=202, response=content)
    return JSONResponse(status_code=202, content=content)


@router.get("/verifications/{verification_id}", response_model=VerificationOut)
async def get_verification(
    verification_id: uuid.UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("viewer"))],
) -> VerificationOut:
    v = await session.get(VerificationRun, verification_id)
    patch = await session.get(PatchCandidate, v.patch_id) if v else None
    incident = await session.get(Incident, patch.incident_id) if patch else None
    if v is None or incident is None or incident.project_id != await project_uuid(session, principal.project_id):
        raise api_error(404, "not_found", "verification not found")
    return verification_out(v)


@router.get("/patches/{patch_id}/verifications", response_model=list[VerificationOut])
async def list_verifications(
    patch_id: uuid.UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("viewer"))],
) -> list[VerificationOut]:
    patch = await _patch(session, principal, patch_id)
    rows = (await session.execute(select(VerificationRun).where(VerificationRun.patch_id == patch.id)
                                  .order_by(VerificationRun.created_at.desc()))).scalars().all()
    return [verification_out(v) for v in rows]
