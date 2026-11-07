# SPDX-License-Identifier: Apache-2.0
# Provenance: upstream-adapted
# Upstream: LayerTrace@2c500731c4011d1a0d510856ae82956e54cec531:apps/control_plane/worker.py
#   (job_staleness_sweep) and models/source.py (SourceStatus semantics).
# Changes: GhostTrace thresholds (stale / disconnected), data-gap records, PRD state mapping.
"""Data-source freshness (PRD FR-01/FR-02).

LayerTrace states are stored (``healthy``/``degraded``/``stale``/
``unavailable``/``not_configured``/``permission_denied``); the API maps them to
the PRD vocabulary ``connected``/``degraded``/``stale``/``disconnected``/
``unsupported``. A source that stops reporting is never shown healthy and the
silence is recorded as a data gap.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ghosttrace.config import get_settings
from ghosttrace.db.models import Project, SourceStatus

PRD_STATE = {
    "healthy": "connected",
    "degraded": "degraded",
    "stale": "stale",
    "unavailable": "disconnected",
    "not_configured": "unsupported",
    "permission_denied": "disconnected",
}
MAX_GAPS = 50


def prd_state(state: str) -> str:
    return PRD_STATE.get(state, "disconnected")


async def record_source_success(
    session: AsyncSession,
    *,
    source_type: str,
    source_instance: str,
    project: Project | None,
    received: int,
    observed_at: datetime,
    unresolved: int = 0,
    latency_ms: int | None = None,
) -> SourceStatus:
    row = (
        await session.execute(
            select(SourceStatus).where(
                SourceStatus.source_type == source_type,
                SourceStatus.source_instance == source_instance,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        row = SourceStatus(
            source_type=source_type,
            source_instance=source_instance,
            state="healthy",
            project_id=project.uuid if project else None,
            capabilities={},
        )
        session.add(row)
    elif row.state in ("stale", "unavailable") and row.last_success_at is not None:
        gaps = list(row.data_gaps or [])
        gaps.append({"from": row.last_success_at.isoformat(), "to": observed_at.isoformat(),
                     "reason": f"no data while {row.state}"})
        row.data_gaps = gaps[-MAX_GAPS:]
    row.state = "degraded" if unresolved else "healthy"
    row.last_success_at = observed_at
    row.latency_ms = latency_ms
    row.error_code = None
    row.error_summary = None
    row.received_count = (row.received_count or 0) + received
    row.unresolved_count = unresolved
    await session.flush()
    return row


async def record_source_error(
    session: AsyncSession, *, source_type: str, source_instance: str, code: str, summary: str,
    dropped: int = 0,
) -> SourceStatus:
    row = (
        await session.execute(
            select(SourceStatus).where(
                SourceStatus.source_type == source_type,
                SourceStatus.source_instance == source_instance,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        row = SourceStatus(source_type=source_type, source_instance=source_instance,
                           state="degraded", capabilities={})
        session.add(row)
    row.state = "degraded" if row.state == "healthy" else row.state
    row.error_code = code[:64]
    row.error_summary = summary[:500]
    row.dropped_count = (row.dropped_count or 0) + max(0, dropped)
    await session.flush()
    return row


async def sweep_staleness(session: AsyncSession, *, now: datetime | None = None) -> list[dict[str, Any]]:
    """Mark silent sources stale / unavailable (never healthy without data)."""

    settings = get_settings()
    now = now or datetime.now(UTC)
    stale_after = timedelta(seconds=settings.ghosttrace_stale_after_seconds)
    gone_after = timedelta(seconds=settings.ghosttrace_disconnected_after_seconds)
    changes: list[dict[str, Any]] = []
    for row in (await session.execute(select(SourceStatus))).scalars().all():
        if row.state in ("not_configured", "permission_denied") or row.last_success_at is None:
            continue
        age = now - row.last_success_at
        target = row.state
        if age >= gone_after:
            target = "unavailable"
        elif age >= stale_after and row.state in ("healthy", "degraded"):
            target = "stale"
        if target != row.state:
            changes.append({"source": f"{row.source_type}/{row.source_instance}", "from": row.state, "to": target})
            row.state = target
    if changes:
        await session.flush()
    return changes
