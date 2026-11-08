# SPDX-License-Identifier: Apache-2.0
# Provenance: original
from __future__ import annotations

import uuid
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ghosttrace.api.auth import Principal, require_role
from ghosttrace.api.errors import api_error
from ghosttrace.audit import chain
from ghosttrace.contracts.api import IntegrationStatus, Page, SourceOut, TargetIn, TargetOut
from ghosttrace.db.models import SourceStatus, Target
from ghosttrace.db.session import get_session
from ghosttrace.ingestion.sources import prd_state
from ghosttrace.integrations_status import integration_statuses
from ghosttrace.projects import ensure_default_project, ensure_default_target

router = APIRouter(prefix="/api/v1/targets", tags=["targets"])


@router.get("", response_model=Page[TargetOut])
async def list_targets(
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("viewer"))],
) -> Page[TargetOut]:
    await ensure_default_target(session)
    rows = (await session.execute(select(Target).where(Target.project_id == principal.project_id)
                                  .order_by(Target.created_at))).scalars().all()
    return Page[TargetOut](items=[TargetOut.model_validate(r) for r in rows])


@router.post("", response_model=TargetOut, status_code=201)
async def create_target(
    body: TargetIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("operator"))],
) -> TargetOut:
    await ensure_default_project(session)
    for path in body.allowed_paths:
        if not path.strip() or path.strip() in (".", "./") or path.startswith("/") or ".." in Path(path).parts \
                or any(ch in path for ch in "*?["):
            raise api_error(422, "invalid_allowed_path",
                            f"allowed path must be a relative file or directory inside the repo (no wildcards): {path}")
    if body.environment == "production" and body.lab_repo_path:
        raise api_error(422, "production_lab_repo", "production targets cannot declare a writable lab repository")
    exists = (await session.execute(select(Target).where(Target.project_id == principal.project_id,
                                                         Target.name == body.name))).scalar_one_or_none()
    if exists:
        raise api_error(409, "target_exists", "a target with this name exists")
    target = Target(project_id=principal.project_id, name=body.name, kind=body.kind, environment=body.environment,
                    code_ref=body.code_ref, allowed_paths=body.allowed_paths, endpoints=body.endpoints,
                    otlp={}, lab_repo_path=body.lab_repo_path, repair_scope={})
    session.add(target)
    await session.flush()
    await chain.append(session, actor_id=principal.actor_id, action="target.create", entity_type="target",
                       entity_id=target.id, details={"name": body.name, "environment": body.environment})
    return TargetOut.model_validate(target)


@router.get("/{target_id}/sources", response_model=list[SourceOut])
async def target_sources(
    target_id: uuid.UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("viewer"))],
) -> list[SourceOut]:
    target = await session.get(Target, target_id)
    if target is None or target.project_id != principal.project_id:
        raise api_error(404, "not_found", "target not found")
    rows = (await session.execute(select(SourceStatus).order_by(SourceStatus.source_type))).scalars().all()
    return [source_out(r) for r in rows]


@router.get("/{target_id}/integrations", response_model=list[IntegrationStatus])
async def target_integrations(
    target_id: uuid.UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("viewer"))],
) -> list[IntegrationStatus]:
    target = await session.get(Target, target_id)
    if target is None or target.project_id != principal.project_id:
        raise api_error(404, "not_found", "target not found")
    return await integration_statuses(session)


def source_out(row: SourceStatus) -> SourceOut:
    return SourceOut(
        source_type=row.source_type, source_instance=row.source_instance, state=prd_state(row.state),
        raw_state=row.state, last_success_at=row.last_success_at, error_code=row.error_code,
        error_summary=row.error_summary, received_count=row.received_count or 0,
        dropped_count=row.dropped_count or 0, unresolved_count=row.unresolved_count or 0,
        data_gaps=list(row.data_gaps or []), updated_at=row.updated_at,
    )
