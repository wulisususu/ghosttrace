# SPDX-License-Identifier: Apache-2.0
# Provenance: original
from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ghosttrace.api.auth import Principal, require_role
from ghosttrace.api.deps import WriteSession
from ghosttrace.api.errors import api_error
from ghosttrace.contracts.api import JobOut, Page
from ghosttrace.db.models import Job
from ghosttrace.db.session import get_session
from ghosttrace.jobs import queue

router = APIRouter(prefix="/api/v1/jobs", tags=["jobs"])


@router.get("", response_model=Page[JobOut])
async def list_jobs(
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("viewer"))],
    executor: str | None = None,
    status: str | None = None,
    kind: str | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> Page[JobOut]:
    query = select(Job).where(Job.project_id == principal.project_id)
    for col, val in (("executor", executor), ("status", status), ("kind", kind)):
        if val:
            query = query.where(getattr(Job, col) == val)
    rows = (await session.execute(query.order_by(Job.created_at.desc()).limit(limit))).scalars().all()
    return Page[JobOut](items=[JobOut.model_validate(r) for r in rows])


@router.get("/{job_id}", response_model=JobOut)
async def get_job(
    job_id: uuid.UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("viewer"))],
) -> JobOut:
    job = await session.get(Job, job_id)
    if job is None or job.project_id != principal.project_id:
        raise api_error(404, "not_found", "job not found")
    return JobOut.model_validate(job)


@router.post("/{job_id}/cancel", response_model=JobOut)
async def cancel_job(
    job_id: uuid.UUID,
    session: WriteSession,
    principal: Annotated[Principal, Depends(require_role("operator"))],
) -> JobOut:
    job = await session.get(Job, job_id)
    if job is None or job.project_id != principal.project_id:
        raise api_error(404, "not_found", "job not found")
    return JobOut.model_validate(await queue.cancel(session, job_id, actor_id=principal.actor_id))
