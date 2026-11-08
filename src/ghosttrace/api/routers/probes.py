# SPDX-License-Identifier: Apache-2.0
# Provenance: upstream-adapted
# Upstream: LayerTrace@2c500731c4011d1a0d510856ae82956e54cec531:apps/control_plane/api/probes.py
# Copyright (c) LayerTrace Project. Modifications Copyright (c) 2026 GhostTrace contributors.
# Changes: GhostTrace settings/session/errors; registration is open only when the probe is the
#   identity authority and PROBE_REGISTRATION_SECRET is set; the bound host is a GhostTrace
#   "lab-host" VM resource (no ZSvirt platform sync, so the zsvirt_enabled branch is dropped);
#   probe credentials are accepted on probe routes only (never by the general API principal);
#   revocation needs the GhostTrace admin role and, like registration, is written to the audit
#   chain; events go through GhostTrace IngestionService (vendored ingest_batch, task projection,
#   task-interruption inference, incident detection) and late-resolved facts are reprocessed after
#   each inventory. Credential hashing, expiry, installation binding, heartbeat accounting and the
#   vendored inventory service (inventory/probe_service.py) are unchanged.
"""Lab-host probe registration, credentials, heartbeat, inventory and events (LayerTrace T081).

- A short-lived registration secret (``PROBE_REGISTRATION_SECRET``) binds an installation ID to a host;
- registration issues a rotating probe credential (only its SHA-256 is stored in
  ``SourceStatus.capabilities``, never the plaintext);
- heartbeats update health, backlog, drops and data gaps;
- a wrong registration secret / probe credential returns 403, an unknown probe 404.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ghosttrace._vendor.layertrace.apps.control_plane.api.errors import ApiError
from ghosttrace._vendor.layertrace.apps.control_plane.inventory.probe_service import (
    apply_probe_inventory,
)
from ghosttrace._vendor.layertrace.packages.contracts.schemas import (
    EventBatch,
    ProbeHeartbeat,
    ProbeRegistration,
    ProbeRegistrationResult,
)
from ghosttrace.api.auth import Principal, require_role
from ghosttrace.audit import chain
from ghosttrace.config import get_settings
from ghosttrace.db.models import Project, Resource, SourceStatus
from ghosttrace.db.session import get_session
from ghosttrace.projects import ensure_default_project
from ghosttrace.wiring import get_container

router = APIRouter(prefix="/api/v1", tags=["probes"])

_bearer = HTTPBearer(auto_error=False)
VM_PROVIDER = "lab-host"


def _registration_token() -> str | None:
    settings = get_settings()
    if settings.ghosttrace_identity_authority != "probe" or settings.probe_registration_secret is None:
        return None
    return settings.probe_registration_secret.get_secret_value() or None


def _hash_credential(credential: str) -> str:
    return hashlib.sha256(credential.encode()).hexdigest()


async def _upsert_vm_resource(
    session: AsyncSession, *, tenant_id: uuid.UUID, project_id: uuid.UUID, vm_source_id: str
) -> Resource:
    now = datetime.now(UTC)
    vm = (
        await session.execute(
            select(Resource).where(
                Resource.project_id == project_id,
                Resource.provider == VM_PROVIDER,
                Resource.source_id == vm_source_id,
                Resource.kind == "vm",
            )
        )
    ).scalar_one_or_none()
    if vm is None:
        vm = Resource(
            tenant_id=tenant_id,
            project_id=project_id,
            kind="vm",
            provider=VM_PROVIDER,
            provider_instance="default",
            source_id=vm_source_id,
            display_name=vm_source_id,
            provenance="manual",
            first_seen=now,
            last_seen=now,
        )
        session.add(vm)
        await session.flush()
    else:
        vm.last_seen = now
    return vm


async def register_probe_core(
    session: AsyncSession,
    *,
    installation_id: str,
    vm_source_id: str,
    profile: str,
    project: Project,
    capabilities: dict[str, Any] | None = None,
    provided_registration_token: str | None = None,
) -> dict[str, Any]:
    settings = get_settings()
    tenant_id = uuid.UUID(settings.tenant_id)

    expected = _registration_token()
    if expected is None:
        raise ApiError(403, "registration_disabled",
                       "probe registration is closed (needs GHOSTTRACE_IDENTITY_AUTHORITY=probe "
                       "and PROBE_REGISTRATION_SECRET)")
    if provided_registration_token is None or not hmac.compare_digest(provided_registration_token, expected):
        raise ApiError(403, "forbidden", "invalid registration secret")

    vm = await _upsert_vm_resource(session, tenant_id=tenant_id, project_id=project.uuid, vm_source_id=vm_source_id)

    # An installation ID bound to another host must be re-registered (409).
    existing = (
        await session.execute(
            select(SourceStatus).where(
                SourceStatus.source_type == "probe",
                SourceStatus.capabilities["installation_id"].astext == installation_id,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        bound_vm = existing.capabilities.get("vm_source_id")
        if bound_vm != vm_source_id:
            raise ApiError(409, "conflict", "installation ID is bound to another host; register again")
        if existing.capabilities.get("credential_revoked_at"):
            raise ApiError(403, "probe_revoked", "this installation's probe credential was revoked; redeploy it")

    credential = secrets.token_urlsafe(32)
    probe_id = existing.id if existing is not None else uuid.uuid4()
    expires_at = datetime.now(UTC) + timedelta(seconds=settings.probe_token_ttl_seconds)
    if existing is None:
        session.add(
            SourceStatus(
                id=probe_id,
                source_type="probe",
                source_instance=str(probe_id),
                state="healthy",
                last_success_at=datetime.now(UTC),
                project_id=project.uuid,
                capabilities={
                    "installation_id": installation_id,
                    "vm_source_id": vm_source_id,
                    "vm_id": str(vm.id),
                    "profile": profile,
                    "credential_sha256": _hash_credential(credential),
                    "credential_expires_at": expires_at.isoformat(),
                },
            )
        )
    else:
        existing.capabilities = {
            **existing.capabilities,
            "credential_sha256": _hash_credential(credential),
            "credential_expires_at": expires_at.isoformat(),
            "profile": profile,
        }
        existing.state = "healthy"
        existing.last_success_at = datetime.now(UTC)
        existing.error_code = None
        existing.error_summary = None
    await session.flush()
    return {"probe_id": str(probe_id), "vm_id": str(vm.id), "credential": credential, "expires_at": expires_at}


async def heartbeat_core(
    session: AsyncSession,
    *,
    probe_id: str,
    observed_at: datetime,
    queue_depth: int,
    dropped_count: int,
    oldest_queued_at: datetime | None = None,
    clock_offset_seconds: float | None = None,
    gaps: list[Any] | None = None,
    provided_credential: str | None = None,
) -> None:
    status = (
        await session.execute(
            select(SourceStatus).where(
                SourceStatus.source_type == "probe",
                SourceStatus.source_instance == probe_id,
            )
        )
    ).scalar_one_or_none()
    if status is None:
        raise ApiError(404, "not_found", "probe not found")
    if provided_credential is None:
        raise ApiError(403, "forbidden", "heartbeat requires the probe credential")
    expected_hash = status.capabilities.get("credential_sha256")
    if not expected_hash or not hmac.compare_digest(_hash_credential(provided_credential), expected_hash):
        raise ApiError(403, "forbidden", "invalid probe credential")
    expires = status.capabilities.get("credential_expires_at")
    if not expires or datetime.fromisoformat(expires) <= datetime.now(UTC):
        raise ApiError(401, "credential_expired", "probe credential expired; register again")

    now = datetime.now(UTC)
    status.state = "healthy" if clock_offset_seconds is None or abs(clock_offset_seconds) <= 5 else "degraded"
    status.last_success_at = now
    status.updated_at = now
    status.latency_ms = max(0, int((now - observed_at).total_seconds() * 1000)) if observed_at <= now else 0
    status.capabilities = {
        **status.capabilities,
        "queue_depth": queue_depth,
        "clock_offset_seconds": clock_offset_seconds,
    }
    status.dropped_count = dropped_count
    queue_lag = None
    if oldest_queued_at is not None:
        queue_lag = max(0.0, (now - oldest_queued_at).total_seconds())
    status.queue_lag_seconds = queue_lag
    if gaps:
        existing_gaps = list(status.data_gaps or [])
        existing_gaps.extend(gaps)
        status.data_gaps = existing_gaps[-100:]
    await session.flush()


@router.post("/probes/register", status_code=201, response_model=ProbeRegistrationResult, include_in_schema=False)
@router.post("/probes:register", status_code=201, response_model=ProbeRegistrationResult,
             summary="Register a lab-host probe with the registration secret")
async def register_probe(
    request: ProbeRegistration,
    session: Annotated[AsyncSession, Depends(get_session)],
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)] = None,
) -> ProbeRegistrationResult:
    project = await ensure_default_project(session)
    result = await register_probe_core(
        session,
        installation_id=request.installation_id,
        vm_source_id=request.vm_ref.external_id,
        profile=request.profile,
        project=project,
        capabilities=dict(request.capabilities),
        provided_registration_token=credentials.credentials if credentials else None,
    )
    await chain.append(session, actor_id=f"probe:{result['probe_id']}", action="probe.register",
                       entity_type="probe", entity_id=result["probe_id"],
                       details={"installation_id": request.installation_id, "host": request.vm_ref.external_id,
                                "expires_at": result["expires_at"].isoformat()})
    return ProbeRegistrationResult(**result)


@router.post("/probes/{probe_id}/heartbeat", status_code=204, include_in_schema=False)
@router.post("/probes/{probe_id}:heartbeat", status_code=204, summary="Probe heartbeat (backlog, drops, gaps)")
async def heartbeat_probe(
    probe_id: uuid.UUID,
    request: ProbeHeartbeat,
    session: Annotated[AsyncSession, Depends(get_session)],
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)] = None,
) -> Response:
    await heartbeat_core(
        session,
        probe_id=str(probe_id),
        observed_at=request.observed_at,
        queue_depth=request.queue_depth,
        dropped_count=request.dropped_count,
        oldest_queued_at=request.oldest_queued_at,
        clock_offset_seconds=request.clock_offset_seconds,
        gaps=request.model_dump(mode="json")["gaps"],
        provided_credential=credentials.credentials if credentials else None,
    )
    return Response(status_code=204)


@router.post("/probes/{probe_id}:revoke", status_code=204, summary="Revoke a probe credential (admin)")
@router.post("/probes/{probe_id}/revoke", status_code=204, include_in_schema=False)
async def revoke_probe(
    probe_id: uuid.UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("admin"))],
) -> Response:
    source = (
        await session.execute(select(SourceStatus).where(SourceStatus.id == probe_id, SourceStatus.source_type == "probe"))
    ).scalar_one_or_none()
    if source is None:
        raise ApiError(404, "not_found", "probe not found")
    now = datetime.now(UTC)
    capabilities = dict(source.capabilities or {})
    capabilities.pop("credential_sha256", None)
    capabilities["credential_expires_at"] = now.isoformat()
    capabilities["credential_revoked_at"] = now.isoformat()
    capabilities["credential_revoked_by"] = principal.actor_id
    source.capabilities = capabilities
    source.state = "unavailable"
    source.error_code = "credential_revoked"
    source.error_summary = "probe credential revoked by an administrator; register again"
    source.updated_at = now
    await session.flush()
    await chain.append(session, actor_id=principal.actor_id, action="probe.revoke", entity_type="probe",
                       entity_id=probe_id)
    return Response(status_code=204)


@dataclass(frozen=True)
class ProbePrincipal:
    """The authoritative host scope of a non-expired probe credential."""

    probe_id: uuid.UUID
    vm_id: uuid.UUID
    tenant_id: uuid.UUID
    project_id: uuid.UUID

    @property
    def actor_id(self) -> str:
        return f"probe:{self.probe_id}"


async def authenticate_probe(session: AsyncSession, credential: str) -> ProbePrincipal | None:
    """Resolve a non-expired probe credential to its authoritative host scope."""
    digest = _hash_credential(credential)
    source = (
        await session.execute(
            select(SourceStatus).where(
                SourceStatus.source_type == "probe",
                SourceStatus.capabilities["credential_sha256"].astext == digest,
            )
        )
    ).scalar_one_or_none()
    if source is None:
        return None
    expires = source.capabilities.get("credential_expires_at")
    try:
        if not expires or datetime.fromisoformat(expires) <= datetime.now(UTC):
            return None
        vm = await session.get(Resource, uuid.UUID(source.capabilities["vm_id"]))
    except (ValueError, KeyError, TypeError):
        return None
    if vm is None:
        return None
    return ProbePrincipal(probe_id=source.id, vm_id=vm.id, tenant_id=vm.tenant_id, project_id=vm.project_id)


async def require_probe(
    probe_id: uuid.UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)] = None,
) -> ProbePrincipal:
    principal = await authenticate_probe(session, credentials.credentials) if credentials else None
    if principal is None:
        raise ApiError(401, "unauthorized", "missing, invalid or expired probe credential")
    if principal.probe_id != probe_id:
        raise ApiError(403, "forbidden", "a probe can only report for itself")
    return principal


class ProbeContainer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    container_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    name: str = Field(max_length=256)
    service_name: str | None = Field(default=None, max_length=256)
    instance_id: str | None = Field(default=None, max_length=512)
    started_at: str | None = Field(default=None, max_length=64)
    created_at: str | None = Field(default=None, max_length=64)
    state: str = Field(
        default="unknown",
        pattern="^(running|stopped|exited|created|paused|restarting|dead|unknown)$",
    )
    limits: dict[str, Any] = Field(default_factory=dict)
    metrics: dict[str, Any] = Field(default_factory=dict)
    image_digest: str | None = Field(default=None, max_length=512)
    labels: dict[str, Any] = Field(default_factory=dict)


class ProbeDependency(BaseModel):
    model_config = ConfigDict(extra="forbid")
    from_instance_id: str = Field(max_length=512)
    to_instance_id: str = Field(max_length=512)


class ProbeInventory(BaseModel):
    model_config = ConfigDict(extra="forbid")
    observed_at: datetime
    containers: list[ProbeContainer] = Field(default_factory=list, max_length=500)
    dependencies: list[ProbeDependency] = Field(default_factory=list, max_length=500)
    complete: bool = True

    @field_validator("observed_at")
    @classmethod
    def timezone_required(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("observed_at must carry a time zone")
        return value


async def _probe_project(session: AsyncSession, principal: ProbePrincipal) -> Project:
    project = (await session.execute(select(Project).where(Project.uuid == principal.project_id))).scalar_one_or_none()
    if project is None:
        raise ApiError(403, "forbidden", "the probe's host is not in a known project")
    return project


@router.post("/probes/{probe_id}:inventory", summary="Probe container inventory (identities and topology)")
@router.post("/probes/{probe_id}/inventory", include_in_schema=False)
async def ingest_probe_inventory(
    request: ProbeInventory,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[ProbePrincipal, Depends(require_probe)],
) -> dict[str, Any]:
    project = await _probe_project(session, principal)
    ingestion = get_container().ingestion
    pending = await ingestion.unresolved_event_ids(session, project)
    result: dict[str, Any] = await apply_probe_inventory(session, principal=principal, inventory=request)
    reprocessed = await ingestion.reprocess_resolved(session, project, pending)
    return {**result, "reprocessed_events": len(reprocessed)}


@router.post("/probes/{probe_id}/events", status_code=202, include_in_schema=False)
async def ingest_probe_events(
    probe_id: uuid.UUID,
    batch: EventBatch,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[ProbePrincipal, Depends(require_probe)],
) -> dict[str, int]:
    project = await _probe_project(session, principal)
    outcome = await get_container().ingestion.ingest_native(
        session, project, batch, source_type="probe_events", source_instance=str(probe_id),
        register_identities=False,
    )
    return outcome.as_ack()
