# SPDX-License-Identifier: Apache-2.0
# Provenance: original
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ghosttrace.api.auth import Principal, require_role
from ghosttrace.api.routers.targets import source_out
from ghosttrace.contracts.api import IntegrationStatus, SourceOut
from ghosttrace.db.models import SourceStatus
from ghosttrace.db.session import get_session
from ghosttrace.integrations_status import integration_statuses

router = APIRouter(prefix="/api/v1", tags=["sources"])


@router.get("/sources", response_model=list[SourceOut])
async def list_sources(
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("viewer"))],
) -> list[SourceOut]:
    rows = (await session.execute(select(SourceStatus).order_by(SourceStatus.source_type))).scalars().all()
    return [source_out(r) for r in rows]


@router.get("/integrations", response_model=list[IntegrationStatus])
async def list_integrations(
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("viewer"))],
) -> list[IntegrationStatus]:
    return await integration_statuses(session)
