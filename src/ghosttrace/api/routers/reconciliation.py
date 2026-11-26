# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Incident workflow reconciliation (spec incident-workflow-reconciliation).

``GET`` returns the read-only plan (operator). ``POST …:apply`` executes exactly that plan (a person with the admin
role, Idempotency-Key, the reviewed ``plan_digest``); automated actors are refused: agents request, people decide.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from ghosttrace.api import idempotency
from ghosttrace.api.auth import Principal, require_role
from ghosttrace.api.deps import WriteSession
from ghosttrace.api.errors import api_error
from ghosttrace.db.session import get_session
from ghosttrace.incidents.reconciliation import PlanChanged, apply_plan, build_plan
from ghosttrace.projects import ensure_default_project, project_uuid

router = APIRouter(prefix="/api/v1/reconciliation", tags=["reconciliation"])

AUTOMATED = ("ghosttrace:", "runner:", "agent:")


class ApplyIn(BaseModel):
    plan_digest: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")


@router.get("/incidents")
async def incident_plan(
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("operator"))],
) -> dict[str, Any]:
    await ensure_default_project(session)
    plan = await build_plan(session, project_id=await project_uuid(session, principal.project_id))
    return plan.as_dict()


@router.post("/incidents:apply")
async def apply_incident_plan(
    request: Request,
    body: ApplyIn,
    session: WriteSession,
    principal: Annotated[Principal, Depends(require_role("admin"))],
) -> JSONResponse:
    if principal.actor_id.startswith(AUTOMATED):
        raise api_error(403, "forbidden", "automated actors cannot apply a reconciliation plan")
    key = idempotency.require_key(request)
    digest = idempotency.digest(body.model_dump())
    replay = await idempotency.replay(session, key=key, actor_id=principal.actor_id, request=request, body_digest=digest)
    if replay:
        return JSONResponse(status_code=replay[0], content=replay[1])
    try:
        result = await apply_plan(session, project_id=await project_uuid(session, principal.project_id),
                                  plan_digest=body.plan_digest, actor_id=principal.actor_id)
    except PlanChanged as exc:
        raise api_error(409, "plan_changed", str(exc)) from exc
    await idempotency.remember(session, key=key, actor_id=principal.actor_id, request=request, body_digest=digest,
                               status=200, response=result)
    return JSONResponse(status_code=200, content=result)
