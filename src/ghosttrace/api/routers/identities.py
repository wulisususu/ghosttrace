# SPDX-License-Identifier: Apache-2.0
# Provenance: upstream-dependency
# Uses (vendored LayerTrace@2c50073): inventory/unresolved.py (pending_identities,
#   reassociate_unresolved, count_unresolved).
"""Unresolved telemetry identities (LayerTrace T066).

Events whose resource reference matches no alias stay ``unresolved`` and
visible. Name / prefix similarity only produces *unconfirmed suggestions*; an
operator confirms one explicitly, which binds the alias, re-associates the
waiting events and re-runs the projections and incident detection for them.
"""

from __future__ import annotations

import re
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ghosttrace._vendor.layertrace.apps.control_plane.inventory.unresolved import (
    count_unresolved,
    pending_identities,
    reassociate_unresolved,
)
from ghosttrace.api import idempotency
from ghosttrace.api.auth import Principal, require_role
from ghosttrace.api.deps import WriteSession
from ghosttrace.api.errors import api_error
from ghosttrace.audit import chain
from ghosttrace.db.models import Relationship, Resource
from ghosttrace.db.session import get_session
from ghosttrace.projects import ensure_default_project
from ghosttrace.wiring import get_container

router = APIRouter(prefix="/api/v1", tags=["identities"])

# Each telemetry identity namespace may only be confirmed onto its own resource kind.
NAMESPACE_KINDS = {"otel.service_instance": "service_instance", "docker.container": "container"}
# English wording for the vendored suggestion reasons (inventory/unresolved.py build_suggestions).
_REASONS = (
    (re.compile(r"^external_id 包含显示名 (.+)$"), "external ID contains the display name '{}'"),
    (re.compile(r"^otel 实例前缀与显示名一致 (.+)$"), "OTel instance prefix matches the display name '{}'"),
)


def _english(reason: str) -> str:
    for pattern, template in _REASONS:
        match = pattern.match(reason)
        if match:
            return template.format(match.group(1))
    return reason


class IdentitySuggestion(BaseModel):
    resource_id: str
    display_name: str
    kind: str | None
    reason: str
    confirmed: bool


class IdentityCandidate(BaseModel):
    """A resource of the right kind an operator may confirm the identity onto."""

    resource_id: str
    display_name: str | None
    kind: str
    via: str


class UnresolvedIdentity(BaseModel):
    namespace: str | None
    external_id: str | None
    event_count: int
    suggestions: list[IdentitySuggestion]
    candidates: list[IdentityCandidate]


class UnresolvedIdentities(BaseModel):
    unresolved_events: int
    identities: list[UnresolvedIdentity]


class ReassociateIn(BaseModel):
    namespace: str = Field(min_length=1, max_length=128)
    external_id: str = Field(min_length=1, max_length=512)
    resource_id: uuid.UUID


class ReassociateOut(BaseModel):
    reassociated_events: int
    reprocessed_events: int
    resource_id: str


@router.get("/identities/unresolved", response_model=UnresolvedIdentities)
async def list_unresolved(
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("viewer"))],
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> UnresolvedIdentities:
    project = await ensure_default_project(session)
    rows = await pending_identities(session, project.uuid, limit=limit)
    identities = []
    for row in rows:
        suggested = {uuid.UUID(str(s["resource_id"])) for s in row["suggestions"]}
        resources = {r.id: r for r in (await session.execute(
            select(Resource).where(Resource.id.in_(suggested)))).scalars().all()} if suggested else {}
        suggestions = [
            IdentitySuggestion(resource_id=str(s["resource_id"]), display_name=s["display_name"],
                               kind=getattr(resources.get(uuid.UUID(str(s["resource_id"]))), "kind", None),
                               reason=_english(s["reason"]), confirmed=bool(s["confirmed"]))
            for s in row["suggestions"]
        ]
        identities.append(UnresolvedIdentity(
            namespace=row["namespace"], external_id=row["external_id"], event_count=row["event_count"],
            suggestions=suggestions,
            candidates=await _candidates(session, NAMESPACE_KINDS.get(row["namespace"] or ""), resources),
        ))
    return UnresolvedIdentities(unresolved_events=await count_unresolved(session, project.uuid), identities=identities)


async def _candidates(session: AsyncSession, kind: str | None, suggested: dict[uuid.UUID, Resource]) -> list[IdentityCandidate]:
    """Suggested resources of the namespace's kind, plus current instances of a suggested service."""
    if kind is None:
        return []
    out = [IdentityCandidate(resource_id=str(r.id), display_name=r.display_name, kind=r.kind, via="suggested")
           for r in suggested.values() if r.kind == kind and r.deleted_at is None]
    services = [r for r in suggested.values() if r.kind == "service"]
    if kind == "service_instance" and services:
        instances = (await session.execute(
            select(Resource, Relationship.to_id).join(Relationship, Relationship.from_id == Resource.id).where(
                Relationship.type == "instance_of", Relationship.valid_to.is_(None),
                Relationship.to_id.in_([s.id for s in services]), Resource.deleted_at.is_(None))
        )).all()
        names = {s.id: s.display_name or s.source_id for s in services}
        seen = {c.resource_id for c in out}
        for resource, service_id in instances:
            if str(resource.id) not in seen:
                out.append(IdentityCandidate(resource_id=str(resource.id), display_name=resource.display_name,
                                             kind=resource.kind, via=f"instance of {names[service_id]}"))
    return out


@router.post("/identities:reassociate", response_model=ReassociateOut,
             summary="Confirm an unresolved identity onto a known resource (operator)")
async def reassociate(
    body: ReassociateIn,
    request: Request,
    session: WriteSession,
    principal: Annotated[Principal, Depends(require_role("operator"))],
) -> Any:
    key = idempotency.require_key(request)
    digest = idempotency.digest(body.model_dump(mode="json"))
    replay = await idempotency.replay(session, key=key, actor_id=principal.actor_id, request=request, body_digest=digest)
    if replay:
        return JSONResponse(status_code=replay[0], content=replay[1])
    project = await ensure_default_project(session)
    resource = (await session.execute(
        select(Resource).where(Resource.id == body.resource_id, Resource.project_id == project.uuid)
    )).scalar_one_or_none()
    if resource is None or resource.deleted_at is not None:
        raise api_error(404, "not_found", "resource not found")
    expected_kind = NAMESPACE_KINDS.get(body.namespace)
    if expected_kind is None:
        raise api_error(422, "unsupported_namespace", f"identities in namespace {body.namespace!r} cannot be confirmed")
    if resource.kind != expected_kind:
        raise api_error(422, "invalid_resource_kind",
                        f"a {body.namespace} identity can only be bound to a {expected_kind}, not a {resource.kind}")
    ingestion = get_container().ingestion
    pending = await ingestion.unresolved_event_ids(session, project)
    count = await reassociate_unresolved(session, namespace=body.namespace, external_id=body.external_id,
                                         resource_id=resource.id)
    if count == 0:
        # Nothing was waiting on this identity; refuse rather than bind an alias nobody asked for.
        raise api_error(409, "nothing_to_reassociate", "no unresolved events carry this identity")
    reprocessed = await ingestion.reprocess_resolved(session, project, pending)
    await chain.append(session, actor_id=principal.actor_id, action="identity.reassociate", entity_type="resource",
                       entity_id=resource.id, decision="confirmed",
                       details={"namespace": body.namespace, "external_id": body.external_id,
                                "events": count, "reprocessed": len(reprocessed)})
    content = ReassociateOut(reassociated_events=count, reprocessed_events=len(reprocessed),
                             resource_id=str(resource.id)).model_dump(mode="json")
    await idempotency.remember(session, key=key, actor_id=principal.actor_id, request=request, body_digest=digest,
                               status=200, response=content)
    return content
