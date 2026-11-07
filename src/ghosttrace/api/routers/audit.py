# SPDX-License-Identifier: Apache-2.0
# Provenance: original
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ghosttrace.api.auth import Principal, require_role
from ghosttrace.audit import chain
from ghosttrace.contracts.api import AuditIntegrityOut, AuditOut, Page
from ghosttrace.db.models import AuditEvent
from ghosttrace.db.session import get_session

router = APIRouter(prefix="/api/v1/audit", tags=["audit"])


@router.get("", response_model=Page[AuditOut])
async def list_audit(
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("viewer"))],
    entity_type: str | None = None,
    entity_id: str | None = None,
    before_seq: int | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> Page[AuditOut]:
    query = select(AuditEvent)
    if entity_type:
        query = query.where(AuditEvent.entity_type == entity_type)
    if entity_id:
        query = query.where(AuditEvent.entity_id == entity_id)
    if before_seq:
        query = query.where(AuditEvent.seq < before_seq)
    rows = list((await session.execute(query.order_by(AuditEvent.seq.desc()).limit(limit + 1))).scalars())
    nxt = str(rows[limit - 1].seq) if len(rows) > limit else None
    return Page[AuditOut](items=[AuditOut.model_validate(r) for r in rows[:limit]], next_cursor=nxt)


@router.get("/integrity", response_model=AuditIntegrityOut)
async def audit_integrity(
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("viewer"))],
) -> AuditIntegrityOut:
    return AuditIntegrityOut(**await chain.verify(session))
