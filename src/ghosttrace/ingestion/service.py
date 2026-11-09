# SPDX-License-Identifier: Apache-2.0
# Provenance: upstream-dependency
# Uses (vendored LayerTrace@2c50073): ingestion/repository.py (ingest_batch,
#   resolve_pending_events), inventory/service.py (upsert_resource, upsert_relationship),
#   tasks/projection.py (apply_task_events), diagnosis/task_interruption.py
#   (infer_task_interruptions), packages/contracts/schemas.py (EventBatch).
"""Telemetry ingestion orchestration.

``ingest_otlp`` / ``ingest_native`` → register observed topology (service,
service instance, container) → vendored LayerTrace ``ingest_batch`` (dedupe,
alias resolution, stage-1 redaction, immutable rows) → derive cross-service
``depends_on`` edges → vendored task projection → vendored task-interruption
inference (container exit / OOM facts from the lab-host probe) → security
decision rows → source freshness. Post-ingest processors (incident detection,
M5) are plugged in through ``IngestionService.post_processors``.

Identity authority (``GHOSTTRACE_IDENTITY_AUTHORITY``): with ``telemetry`` (the
default, no probe) OTLP resources and event batches register their own service
instances. With ``probe`` the lab-host probe owns container / instance identity
as in LayerTrace: telemetry only references instances and stays unresolved
until the probe inventory names them; ``reprocess_resolved`` then re-runs the
projections for the events that resolved late (LayerTrace T066).
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from ghosttrace._vendor.layertrace.apps.control_plane.diagnosis.task_interruption import (
    INSTANCE_EXIT_TYPES,
    infer_task_interruptions,
)
from ghosttrace._vendor.layertrace.apps.control_plane.ingestion.repository import (
    ingest_batch,
    resolve_pending_events,
)
from ghosttrace._vendor.layertrace.apps.control_plane.inventory.service import (
    upsert_relationship,
    upsert_resource,
)
from ghosttrace._vendor.layertrace.apps.control_plane.tasks.projection import apply_task_events
from ghosttrace._vendor.layertrace.packages.contracts.schemas import EventBatch, EventInput
from ghosttrace.config import get_settings
from ghosttrace.db.models import Event, Project, Resource, SecurityEvent
from ghosttrace.ingestion.otlp import (
    CONTAINER_NAMESPACE,
    INSTANCE_NAMESPACE,
    OTLPBatch,
    ServiceIdentity,
    parse_otlp,
    to_events,
)
from ghosttrace.ingestion.redact import redact_for_storage
from ghosttrace.ingestion.sources import record_source_success

PROVIDER = "otel"


@dataclass
class IngestionOutcome:
    accepted: int = 0
    duplicate: int = 0
    unresolved: int = 0
    rejected: int = 0
    trace_ids: set[str] = field(default_factory=set)
    event_ids: list[uuid.UUID] = field(default_factory=list)

    def as_ack(self) -> dict[str, int]:
        return {
            "accepted": self.accepted,
            "duplicate": self.duplicate,
            "unresolved": self.unresolved,
            "rejected": self.rejected,
        }


PostProcessor = Callable[[AsyncSession, Project, list[Event]], Awaitable[None]]


def telemetry_registers_identities() -> bool:
    return get_settings().ghosttrace_identity_authority == "telemetry"


class IngestionService:
    def __init__(self, post_processors: Iterable[PostProcessor] = ()) -> None:
        self.post_processors = list(post_processors)

    # ------------------------------------------------------------------ topology
    async def register_identity(
        self, session: AsyncSession, project: Project, identity: ServiceIdentity, *, at: datetime
    ) -> Resource:
        tenant_id = uuid.UUID(get_settings().tenant_id)
        common: dict[str, Any] = {"tenant_id": tenant_id, "project_id": project.uuid, "provider": PROVIDER,
                                  "provider_instance": project.id, "provenance": "observed"}

        async def upsert(kind: str, source_id: str, **kw: Any) -> Resource:
            # Vendored upsert_resource sets last_seen = now. LayerTrace passes ingestion time; GhostTrace
            # passes the span's own time, and exporters deliver batches out of order (seen on the first
            # real lab run), so never move last_seen backwards (CHECK first_seen <= last_seen).
            last = (await session.execute(select(Resource.last_seen).where(
                Resource.tenant_id == tenant_id, Resource.provider == PROVIDER,
                Resource.provider_instance == project.id, Resource.kind == kind,
                Resource.source_id == source_id))).scalar_one_or_none()
            return await upsert_resource(session, kind=kind, source_id=source_id, now=max(at, last) if last else at,
                                         **common, **kw)

        service = await upsert("service", identity.service, display_name=identity.service)
        instance = await upsert(
            "service_instance", identity.instance_id,
            display_name=identity.instance_id,
            attributes={"service": identity.service, "process_start": identity.process_start, **identity.attributes},
            namespace=INSTANCE_NAMESPACE, external_id=identity.instance_id,
        )
        await upsert_relationship(
            session, tenant_id=tenant_id, project_id=project.uuid, from_id=instance.id,
            type_="instance_of", to_id=service.id, valid_from=at, valid_to=None,
            source="otel.resource", provenance="observed", from_kind="service_instance", to_kind="service",
        )
        if identity.container_id:
            container = await upsert(
                "container", identity.container_id,
                display_name=identity.container_id[:12],
                attributes={"service": identity.service, "started_at": identity.process_start},
                namespace=CONTAINER_NAMESPACE, external_id=identity.container_id,
            )
            await upsert_relationship(
                session, tenant_id=tenant_id, project_id=project.uuid, from_id=container.id,
                type_="runs", to_id=instance.id, valid_from=at, valid_to=None,
                source="otel.resource", provenance="observed", from_kind="container", to_kind="service_instance",
            )
        return instance

    async def derive_dependencies(self, session: AsyncSession, project: Project, trace_ids: Iterable[str]) -> int:
        """Server span whose parent span runs in another instance ⇒ caller depends_on callee."""

        ids = [t for t in trace_ids if t]
        if not ids:
            return 0
        child = aliased(Event)
        parent = aliased(Event)
        rows = (
            await session.execute(
                select(parent.resource_id, child.resource_id, child.occurred_at)
                .join(parent, and_(parent.trace_id == child.trace_id, parent.span_id == child.parent_span_id))
                .where(
                    child.project_id == project.uuid,
                    child.trace_id.in_(ids),
                    child.type == "span.ended",
                    parent.type == "span.ended",
                    child.payload["span_kind"].astext == "server",
                    child.resource_id.is_not(None),
                    parent.resource_id.is_not(None),
                    child.resource_id != parent.resource_id,
                )
            )
        ).all()
        tenant_id = uuid.UUID(get_settings().tenant_id)
        created = 0
        for caller, callee, at in rows:
            if caller is None or callee is None:
                continue
            rel = await upsert_relationship(
                session, tenant_id=tenant_id, project_id=project.uuid, from_id=caller,
                type_="depends_on", to_id=callee, valid_from=at, valid_to=None,
                source="otel.trace", provenance="observed",
                from_kind="service_instance", to_kind="service_instance",
            )
            created += 1 if rel is not None else 0
        return created

    # ------------------------------------------------------------------ ingestion
    async def _persist(
        self, session: AsyncSession, project: Project, events: list[EventInput], *, source_type: str,
        source_instance: str, received_at: datetime,
    ) -> IngestionOutcome:
        outcome = IngestionOutcome()
        if not events:
            return outcome
        tenant_id = uuid.UUID(get_settings().tenant_id)
        for start in range(0, len(events), 500):
            chunk = events[start : start + 500]
            result = await ingest_batch(
                session, tenant_id=tenant_id, project_id=project.uuid,
                batch=EventBatch(schema_version="1.0", events=chunk),
            )
            outcome.accepted += result.accepted
            outcome.duplicate += result.duplicate
            outcome.unresolved += result.unresolved
            outcome.rejected += result.rejected
        ids = [e.event_id for e in events]
        rows = (
            await session.execute(
                select(Event).where(Event.project_id == project.uuid, Event.event_id.in_(ids))
            )
        ).scalars().all()
        fresh = [r for r in rows if r.ingested_at >= received_at]
        outcome.event_ids = [r.id for r in fresh]
        outcome.trace_ids = {r.trace_id for r in fresh if r.trace_id}
        await resolve_pending_events(session, project.uuid)
        await self._project(session, fresh)
        await self._record_security_events(session, project, [r for r in fresh if r.type == "security.tool_decision"])
        await record_source_success(
            session, source_type=source_type, source_instance=source_instance, project=project,
            received=len(fresh), observed_at=received_at,
            unresolved=outcome.unresolved,
        )
        for processor in self.post_processors:
            await processor(session, project, fresh)
        return outcome

    @staticmethod
    async def _project(session: AsyncSession, events: list[Event]) -> None:
        """Vendored projections, in LayerTrace pipeline order (task state, then interruptions)."""
        ordered = sorted(events, key=lambda e: (e.occurred_at, e.observed_at))
        await apply_task_events(session, [r for r in ordered if r.type.startswith("task.")])
        await infer_task_interruptions(
            session, [r for r in ordered if r.type in INSTANCE_EXIT_TYPES and r.resource_id]
        )

    async def unresolved_event_ids(self, session: AsyncSession, project: Project) -> set[uuid.UUID]:
        rows = await session.execute(
            select(Event.id).where(Event.project_id == project.uuid, Event.resolution_state == "unresolved")
        )
        return set(rows.scalars().all())

    async def reprocess_resolved(
        self, session: AsyncSession, project: Project, previously_unresolved: set[uuid.UUID]
    ) -> list[Event]:
        """Re-run projections and post-processors for events whose identity resolved late."""
        if not previously_unresolved:
            return []
        rows = list((await session.execute(
            select(Event).where(Event.id.in_(previously_unresolved), Event.resolution_state == "resolved")
        )).scalars().all())
        if not rows:
            return []
        await self._project(session, rows)
        for processor in self.post_processors:
            await processor(session, project, rows)
        return rows

    async def ingest_otlp(
        self, session: AsyncSession, project: Project, body: bytes, content_type: str,
        *, received_at: datetime | None = None,
    ) -> IngestionOutcome:
        received_at = received_at or datetime.now(UTC)
        batch: OTLPBatch = parse_otlp(body, content_type)
        if telemetry_registers_identities():
            for identity in batch.identities.values():
                first = min((s.start for s in batch.spans if s.identity is identity), default=received_at)
                await self.register_identity(session, project, identity, at=first)
        events = to_events(batch, received_at=received_at)
        services = sorted({i.service for i in batch.identities.values()})
        outcome = await self._persist(
            session, project, events, source_type="otel",
            source_instance=",".join(services)[:128] or "otel", received_at=received_at,
        )
        await self.derive_dependencies(session, project, outcome.trace_ids)
        return outcome

    async def ingest_native(
        self, session: AsyncSession, project: Project, batch: EventBatch,
        *, received_at: datetime | None = None, source_instance: str | None = None,
        source_type: str = "task_events", register_identities: bool = True,
    ) -> IngestionOutcome:
        received_at = received_at or datetime.now(UTC)
        # Native task events name their instance explicitly; register it so aliases resolve
        # (only while telemetry is the identity authority, and never for probe uploads).
        for event in batch.events if register_identities and telemetry_registers_identities() else ():
            if event.resource_ref.namespace == INSTANCE_NAMESPACE:
                ext = event.resource_ref.external_id
                service = ext.split("@", 1)[0]
                await self.register_identity(
                    session, project,
                    ServiceIdentity(service=service, instance_id=ext, container_id=None,
                                    process_start=None, attributes={}),
                    at=event.occurred_at,
                )
        sources = sorted({e.source for e in batch.events})
        cleaned_events = []
        for event in batch.events:
            attributes, removed = redact_for_storage(event.attributes)
            if removed:
                attributes["_redacted"] = {"removed_keys": removed}
            cleaned_events.append(event.model_copy(update={"attributes": attributes}))
        return await self._persist(
            session, project, cleaned_events, source_type=source_type,
            source_instance=source_instance or ",".join(sources)[:128], received_at=received_at,
        )

    # ------------------------------------------------------------------ security
    async def _record_security_events(self, session: AsyncSession, project: Project, rows: list[Event]) -> None:
        for row in rows:
            p: dict[str, Any] = row.payload or {}
            session.add(
                SecurityEvent(
                    project_id=project.id,
                    source=str(p.get("security_source") or "aegis_in_process"),
                    provider_status=str(p.get("provider_status") or "available"),
                    rule_id=p.get("rule_id"),
                    rule_ids=list(p.get("rule_ids") or []),
                    tool_name=str(p.get("tool_name") or "unknown"),
                    action_digest=str(p.get("action_digest") or ""),
                    behavior_fingerprint=p.get("behavior_fingerprint"),
                    decision=str(p.get("decision") or "error"),
                    executed=bool(p.get("executed")),
                    risk_score=p.get("risk_score"),
                    reason=p.get("reason"),
                    trace_id=row.trace_id,
                    task_id=(row.correlation or {}).get("task_id"),
                    span_id=row.span_id,
                    session_id=p.get("session_ref"),
                )
            )
        if rows:
            await session.flush()
