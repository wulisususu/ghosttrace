# SPDX-License-Identifier: Apache-2.0
# Provenance: original
from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ghosttrace.api.auth import Principal, require_role
from ghosttrace.api.errors import api_error
from ghosttrace.audit import chain
from ghosttrace.contracts.api import (
    AcknowledgeIn,
    EvidenceOut,
    IncidentDetail,
    IncidentEvidenceOut,
    IncidentSummary,
    Page,
    SecurityReviewIn,
    SeverityIn,
    TimelineItem,
    TransitionIn,
)
from ghosttrace.db.models import Diagnosis, Event, Evidence, Incident
from ghosttrace.db.session import get_session
from ghosttrace.incidents.repository import SqlIncidentRepository
from ghosttrace.incidents.workflow import ConcurrentModification, TransitionError
from ghosttrace.projects import ensure_default_project, project_uuid

router = APIRouter(prefix="/api/v1/incidents", tags=["incidents"])


async def _incident(session: AsyncSession, principal: Principal, incident_id: uuid.UUID) -> Incident:
    incident = await session.get(Incident, incident_id)
    if incident is None or incident.project_id != await project_uuid(session, principal.project_id):
        raise api_error(404, "not_found", "incident not found")
    return incident


def incident_kind(category: str | None) -> str:
    return "security" if (category or "").startswith("security.") else "business"


def _summary(incident: Incident, reliability: dict) -> IncidentSummary:  # type: ignore[type-arg]
    data = IncidentSummary.model_validate(incident)
    data.data_reliability = reliability
    data.kind = incident_kind(incident.category)  # type: ignore[assignment]
    return data


@router.get("", response_model=Page[IncidentSummary])
async def list_incidents(
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("viewer"))],
    severity: str | None = None,
    state: str | None = None,
    workflow_status: str | None = None,
    category: str | None = None,
    trace_id: str | None = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    since: datetime | None = None,
    kind: Literal["business", "security"] | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: str | None = None,
) -> Page[IncidentSummary]:
    await ensure_default_project(session)
    repo = SqlIncidentRepository(session)
    rows, next_cursor = await repo.list(
        project_id=await project_uuid(session, principal.project_id),
        filters={"severity": severity, "state": state, "workflow_status": workflow_status, "category": category,
                 "trace_id": trace_id, "q": q, "since": since, "kind": kind},
        limit=limit, cursor=cursor,
    )
    reliability = await repo.reliability()
    return Page[IncidentSummary](items=[_summary(r, reliability) for r in rows], next_cursor=next_cursor)


@router.get("/{incident_id}", response_model=IncidentDetail)
async def get_incident(
    incident_id: uuid.UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("viewer"))],
) -> IncidentDetail:
    incident = await _incident(session, principal, incident_id)
    repo = SqlIncidentRepository(session)
    latest = (await session.execute(select(Diagnosis.id).where(Diagnosis.incident_id == incident.id)
                                    .order_by(Diagnosis.revision.desc()).limit(1))).scalar_one_or_none()
    from ghosttrace.incidents.recovery_evidence import recovery_summary

    detail = IncidentDetail(**_summary(incident, await repo.reliability()).model_dump(),
                            symptom_resource=await repo.symptom_resource(incident),
                            alerts=await repo.alerts(incident), transitions=await repo.transitions(incident.id),
                            latest_diagnosis_id=latest, recovery=await recovery_summary(session, incident))
    return detail


@router.get("/{incident_id}/timeline", response_model=list[TimelineItem])
async def incident_timeline(
    incident_id: uuid.UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("viewer"))],
) -> list[TimelineItem]:
    incident = await _incident(session, principal, incident_id)
    return [TimelineItem(**i) for i in await SqlIncidentRepository(session).timeline(incident)]


def _evidence_out(e: Evidence) -> EvidenceOut:
    return EvidenceOut(id=e.id, kind=e.kind, claim=e.claim, source_ref=e.source_ref, summary=e.summary or {},
                       location=e.location, provenance=e.provenance, source_type=e.source_type,
                       range_start=e.range_start, range_end=e.range_end, source_expired=e.source_expired)


@router.get("/{incident_id}/evidence", response_model=IncidentEvidenceOut)
async def incident_evidence(
    incident_id: uuid.UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("viewer"))],
) -> IncidentEvidenceOut:
    incident = await _incident(session, principal, incident_id)
    diagnosis = (await session.execute(select(Diagnosis).where(Diagnosis.incident_id == incident.id)
                                       .order_by(Diagnosis.revision.desc()).limit(1))).scalar_one_or_none()
    related: list[dict] = []  # type: ignore[type-arg]
    if incident.trace_id:
        for ev in (await session.execute(select(Event).where(Event.trace_id == incident.trace_id,
                                                             Event.severity.in_(("error", "critical")))
                                         .order_by(Event.occurred_at))).scalars():
            related.append({"event_id": str(ev.id), "type": ev.type, "occurred_at": ev.occurred_at.isoformat(),
                            "service": ev.service, "source_type": ev.source_type, "payload": ev.payload})
    if diagnosis is None:
        return IncidentEvidenceOut(incident_id=incident.id, diagnosis_revision=None, supporting=[], contradicting=[],
                                   missing=["no diagnosis has been generated yet"], related_events=related)
    ids = list(diagnosis.supporting_evidence_ids) + list(diagnosis.contradicting_evidence_ids)
    rows = {e.id: e for e in (await session.execute(select(Evidence).where(Evidence.id.in_(ids)))).scalars()} if ids else {}
    return IncidentEvidenceOut(
        incident_id=incident.id, diagnosis_revision=diagnosis.revision,
        supporting=[_evidence_out(rows[i]) for i in diagnosis.supporting_evidence_ids if i in rows],
        contradicting=[_evidence_out(rows[i]) for i in diagnosis.contradicting_evidence_ids if i in rows],
        missing=[str(m) for m in diagnosis.missing_evidence], related_events=related,
    )


@router.post("/{incident_id}/transitions", response_model=IncidentSummary)
async def transition_incident(
    incident_id: uuid.UUID,
    body: TransitionIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("operator"))],
) -> IncidentSummary:
    incident = await _incident(session, principal, incident_id)
    repo = SqlIncidentRepository(session)
    try:
        updated = await repo.transition(incident.id, body.to_status, actor_id=principal.actor_id, reason=body.reason,
                                        basis={"manual": True}, expected_version=body.expected_version)
    except TransitionError as exc:
        raise api_error(409, "invalid_transition", str(exc)) from exc
    except ConcurrentModification as exc:
        raise api_error(409, "version_conflict", "incident was modified; reload and retry") from exc
    return _summary(updated, await repo.reliability())


@router.post("/{incident_id}/acknowledge", response_model=IncidentSummary)
async def acknowledge_incident(
    incident_id: uuid.UUID,
    body: AcknowledgeIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("operator"))],
) -> IncidentSummary:
    from ghosttrace._vendor.layertrace.apps.control_plane.incidents.service import (
        transition as lt_transition,
    )

    incident = await _incident(session, principal, incident_id)
    if incident.row_version != body.expected_version:
        raise api_error(409, "version_conflict", "incident was modified; reload and retry")
    try:
        lt_transition(incident.state, "acknowledged")  # LayerTrace lifecycle rule
    except ValueError as exc:
        raise api_error(409, "invalid_transition", str(exc)) from exc
    incident.state = "acknowledged"
    incident.acknowledged_by = principal.actor_id
    incident.acknowledged_at = datetime.now(UTC)
    incident.row_version += 1
    await chain.append(session, actor_id=principal.actor_id, action="incident.acknowledge", entity_type="incident",
                       entity_id=incident.id)
    await session.flush()
    return _summary(incident, await SqlIncidentRepository(session).reliability())


@router.post("/{incident_id}/security-review", response_model=IncidentSummary)
async def security_review(
    incident_id: uuid.UUID,
    body: SecurityReviewIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("approver"))],
) -> IncidentSummary:
    """Contain a blocked dangerous tool call after checking the block held (never by running the tool)."""

    from ghosttrace.incidents.security_review import ReviewRefused, review

    await _incident(session, principal, incident_id)
    try:
        updated = await review(session, incident_id, actor_id=principal.actor_id, note=body.note,
                               expected_version=body.expected_version)
    except ReviewRefused as exc:
        raise api_error(exc.status, exc.code, str(exc)) from exc
    return _summary(updated, await SqlIncidentRepository(session).reliability())


@router.post("/{incident_id}/severity", response_model=IncidentSummary)
async def change_severity(
    incident_id: uuid.UUID,
    body: SeverityIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("operator"))],
) -> IncidentSummary:
    incident = await _incident(session, principal, incident_id)
    if incident.row_version != body.expected_version:
        raise api_error(409, "version_conflict", "incident was modified; reload and retry")
    previous = incident.severity
    incident.severity = body.severity
    incident.row_version += 1
    await chain.append(session, actor_id=principal.actor_id, action="incident.severity", entity_type="incident",
                       entity_id=incident.id, decision=body.severity,
                       details={"from": previous, "to": body.severity, "reason": body.reason})
    await session.flush()
    return _summary(incident, await SqlIncidentRepository(session).reliability())
