# SPDX-License-Identifier: Apache-2.0
# Provenance: upstream-adapted
# Upstream: LayerTrace@2c500731c4011d1a0d510856ae82956e54cec531:apps/control_plane/retention.py
# Copyright (c) LayerTrace Project. Modifications Copyright (c) 2026 GhostTrace contributors.
# Changes: GhostTrace models/settings; diagnoses that a patch candidate or reproduction still
#   references are kept (deleting them would cascade into repair, verification and approval
#   records, which PRD §11.5 requires to be kept) — see docs/adr/0011-retention-keeps-repair-trail.md.
"""Retention enforcement for PostgreSQL facts and evidence references."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from ghosttrace._vendor.layertrace.apps.control_plane.diagnosis.evidence import (
    mark_expired_evidence,
)
from ghosttrace.config import Settings, get_settings
from ghosttrace.db.models import Diagnosis, Event, PatchCandidate, Reproduction


@dataclass(frozen=True)
class RetentionResult:
    expired_evidence: int
    deleted_events: int
    deleted_diagnoses: int
    kept_referenced_diagnoses: int
    metrics_days: int
    span_days: int
    event_days: int
    diagnosis_days: int

    def as_dict(self) -> dict[str, int]:
        return asdict(self)


async def enforce_retention(
    session: AsyncSession,
    *,
    now: datetime | None = None,
    settings: Settings | None = None,
) -> RetentionResult:
    """Apply configured PostgreSQL retention and preserve expired evidence summaries."""
    current = now or datetime.now(UTC)
    policy = settings or get_settings()
    expired_evidence = await mark_expired_evidence(session, now=current)

    event_result = await session.execute(
        delete(Event).where(
            Event.observed_at < current - timedelta(days=policy.retention_event_days)
        )
    )
    diagnosis_cutoff = current - timedelta(days=policy.retention_diagnosis_days)
    referenced = exists().where(PatchCandidate.diagnosis_id == Diagnosis.id) | exists().where(
        Reproduction.diagnosis_id == Diagnosis.id
    )
    kept = len(
        (
            await session.execute(
                select(Diagnosis.id).where(Diagnosis.created_at < diagnosis_cutoff, referenced)
            )
        ).all()
    )
    diagnosis_result = await session.execute(
        delete(Diagnosis).where(Diagnosis.created_at < diagnosis_cutoff, ~referenced)
    )
    await session.flush()
    return RetentionResult(
        expired_evidence=expired_evidence,
        deleted_events=getattr(event_result, "rowcount", 0) or 0,
        deleted_diagnoses=getattr(diagnosis_result, "rowcount", 0) or 0,
        kept_referenced_diagnoses=kept,
        metrics_days=policy.retention_metrics_days,
        span_days=policy.retention_span_days,
        event_days=policy.retention_event_days,
        diagnosis_days=policy.retention_diagnosis_days,
    )
