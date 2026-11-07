# SPDX-License-Identifier: Apache-2.0
# Provenance: original
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ghosttrace.api.auth import Principal, require_role
from ghosttrace.contracts.api import Page, SecurityEventOut
from ghosttrace.db.models import SecurityEvent
from ghosttrace.db.session import get_session

router = APIRouter(prefix="/api/v1/security", tags=["security"])


@router.get("/events", response_model=Page[SecurityEventOut])
async def security_events(
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("viewer"))],
    decision: str | None = None,
    trace_id: str | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> Page[SecurityEventOut]:
    query = select(SecurityEvent).where(SecurityEvent.project_id == principal.project_id)
    if decision:
        query = query.where(SecurityEvent.decision == decision)
    if trace_id:
        query = query.where(SecurityEvent.trace_id == trace_id)
    rows = (await session.execute(query.order_by(SecurityEvent.created_at.desc()).limit(limit))).scalars().all()
    return Page[SecurityEventOut](items=[SecurityEventOut.model_validate(r) for r in rows])
