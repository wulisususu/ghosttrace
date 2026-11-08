# SPDX-License-Identifier: Apache-2.0
# Provenance: upstream-adapted
# Upstream: LayerTrace@2c500731c4011d1a0d510856ae82956e54cec531:tests/integration/test_retention.py
# Changes: GhostTrace models/fixtures; the deploy/retention.env check is replaced by the settings
#   defaults check (GhostTrace configures retention through .env); added the repair-trail case
#   (ADR-0011).
"""Retention policy integration tests (LayerTrace T142)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from ghosttrace.config import Settings
from ghosttrace.db.models import Diagnosis, Event, Evidence, Incident, PatchCandidate
from ghosttrace.projects import ensure_default_project, ensure_default_target
from ghosttrace.worker.retention import enforce_retention

pytestmark = [pytest.mark.pg, pytest.mark.integration, pytest.mark.upstream]

NOW = datetime(2026, 9, 22, 12, 0, tzinfo=UTC)


def _event(tenant: uuid.UUID, project: uuid.UUID, event_id: str, age_days: int) -> Event:
    at = NOW - timedelta(days=age_days)
    return Event(event_id=event_id, tenant_id=tenant, project_id=project,
                 resource_ref={"namespace": "test", "external_id": event_id}, type="test.event", occurred_at=at,
                 observed_at=at, severity="info", payload={}, source="retention-test", provenance="observed",
                 resolution_state="unresolved")


def _diagnosis(incident_id: uuid.UUID, revision: int, age_days: int) -> Diagnosis:
    at = NOW - timedelta(days=age_days)
    return Diagnosis(incident_id=incident_id, revision=revision, window_start=at - timedelta(minutes=1), window_end=at,
                     candidates=[], supporting_evidence_ids=[], contradicting_evidence_ids=[], missing_evidence=[],
                     observed_impact={}, potential_impact={}, rule_versions={}, time_confidence="trusted",
                     context_truncated=False, created_at=at)


async def _incident(session, settings, fingerprint: str) -> tuple[uuid.UUID, uuid.UUID, Incident]:  # type: ignore[no-untyped-def]
    project = await ensure_default_project(session)
    tenant = uuid.UUID(settings.tenant_id)
    incident = Incident(tenant_id=tenant, project_id=project.uuid, fingerprint=fingerprint, state="resolved",
                        severity="P2", first_seen=NOW - timedelta(days=40), last_seen=NOW - timedelta(days=29),
                        resolved_at=NOW - timedelta(days=29), alert_count=1)
    session.add(incident)
    await session.flush()
    return tenant, project.uuid, incident


POLICY = dict(retention_metrics_days=7, retention_span_days=3, retention_event_days=30, retention_diagnosis_days=30)


async def test_retention_deletes_old_events_and_marks_evidence_expired(session, settings) -> None:  # type: ignore[no-untyped-def]
    tenant, project, incident = await _incident(session, settings, "retention-incident")
    session.add_all([
        _event(tenant, project, "retention-old", 31),
        _event(tenant, project, "retention-fresh", 29),
        Evidence(tenant_id=tenant, project_id=project, kind="metric", range_start=NOW - timedelta(days=8),
                 range_end=NOW - timedelta(days=8), source_ref="metric:expired-retention-test",
                 summary={"average": 1.0}, query_parameters={}, provenance="observed", expires_at=NOW,
                 source_expired=False, retention_days=7),
        _diagnosis(incident.id, 1, 31),
        _diagnosis(incident.id, 2, 29),
    ])
    await session.commit()

    result = await enforce_retention(session, now=NOW, settings=settings.model_copy(update=POLICY))
    await session.commit()

    remaining = (await session.execute(select(Event.event_id))).scalars().all()
    revisions = (await session.execute(select(Diagnosis.revision).order_by(Diagnosis.revision))).scalars().all()
    evidence = (await session.execute(
        select(Evidence).where(Evidence.source_ref == "metric:expired-retention-test"))).scalar_one()
    assert result.deleted_events == 1
    assert result.deleted_diagnoses == 1
    assert result.expired_evidence == 1
    assert remaining == ["retention-fresh"]
    assert revisions == [2]
    assert evidence.source_expired is True
    assert "source_expired_notice" in evidence.summary


async def test_retention_keeps_diagnoses_behind_patches(session, settings) -> None:  # type: ignore[no-untyped-def]
    """GhostTrace addition (ADR-0011): a diagnosis that a patch candidate depends on is never deleted."""

    _, _, incident = await _incident(session, settings, "retention-repair")
    old = _diagnosis(incident.id, 1, 45)
    session.add(old)
    await session.flush()
    target = await ensure_default_target(session)
    session.add(PatchCandidate(diagnosis_id=old.id, incident_id=incident.id, target_id=target.id, version=1,
                               source_commit="a" * 40, diff_digest="sha256:" + "0" * 64, diff_text="diff",
                               prompt_version="manual-v1", status="proposed"))
    await session.commit()

    result = await enforce_retention(session, now=NOW, settings=settings.model_copy(update=POLICY))
    await session.commit()

    assert result.deleted_diagnoses == 0 and result.kept_referenced_diagnoses == 1
    assert (await session.execute(select(PatchCandidate))).scalar_one().diagnosis_id == old.id


def test_retention_defaults_match_layertrace() -> None:
    settings = Settings()
    assert (settings.retention_metrics_days, settings.retention_span_days) == (7, 3)
    assert (settings.retention_event_days, settings.retention_diagnosis_days) == (30, 30)
