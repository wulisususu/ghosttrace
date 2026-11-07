# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Import LayerTrace facts as *referenced evidence* (never as GhostTrace native incidents).

Each imported row keeps the upstream id, collection time, instance identity and
the ``layertrace`` source label (PRD §5.1 step 2). LayerTrace incidents and
diagnoses become evidence GhostTrace diagnoses may cite; they are not copied
into GhostTrace's incident table.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ghosttrace.adapters.layertrace.client import LayerTraceClient, LayerTraceError
from ghosttrace.config import get_settings
from ghosttrace.db.models import Evidence, Project
from ghosttrace.ingestion.sources import record_source_error, record_source_success


async def _upsert_evidence(session: AsyncSession, project: Project, *, source_ref: str, kind: str,
                           start: datetime, end: datetime, summary: dict[str, Any], provenance: str,
                           claim: str) -> bool:
    exists = (await session.execute(select(Evidence.id).where(Evidence.project_id == project.uuid,
                                                              Evidence.source_ref == source_ref))).scalar_one_or_none()
    if exists:
        return False
    session.add(Evidence(
        tenant_id=uuid.UUID(get_settings().tenant_id), project_id=project.uuid, kind=kind, range_start=start,
        range_end=max(start, end), source_ref=source_ref, summary=summary, query_parameters={"upstream": "layertrace"},
        provenance=provenance if provenance in ("observed", "simulated", "replayed", "inferred", "manual") else "observed",
        claim=claim, source_type="live_execution" if provenance == "observed" else "recorded_response_replay",
    ))
    return True


async def sync_snapshot(session: AsyncSession, project: Project, client: LayerTraceClient, *, limit: int = 50) -> dict[str, Any]:
    collected_at = datetime.now(UTC)
    try:
        status = await client.status()
        incidents = await client.incidents(limit=limit)
        tasks = await client.tasks(limit=limit)
    except LayerTraceError as exc:
        await record_source_error(session, source_type="layertrace", source_instance=client.base_url,
                                  code=exc.kind, summary=str(exc))
        return {"ok": False, "error": exc.kind}
    imported = 0
    for inc in incidents.items:
        diagnoses = await client.diagnoses(inc.id)
        latest = diagnoses[-1] if diagnoses else None
        imported += await _upsert_evidence(
            session, project, source_ref=f"layertrace:incident:{inc.id}:rev:{latest.revision if latest else 0}",
            kind="layertrace_incident", start=inc.first_seen, end=inc.last_seen,
            summary={"upstream_id": inc.id, "fingerprint": inc.fingerprint, "state": inc.state,
                     "severity": inc.severity, "collected_at": collected_at.isoformat(),
                     "top_candidate": latest.candidates[0].model_dump() if latest and latest.candidates else None,
                     "missing_evidence": latest.missing_evidence if latest else []},
            provenance="observed",
            claim=f"LayerTrace incident {inc.id} ({inc.severity}, {inc.state})"
                  + (f": top candidate {latest.candidates[0].rule_id} {latest.candidates[0].support_level}" if latest and latest.candidates else ""),
        )
    for task in tasks.items:
        imported += await _upsert_evidence(
            session, project, source_ref=f"layertrace:task:{task.id}:{task.status}",
            kind="layertrace_task", start=task.started_at, end=task.ended_at or task.started_at,
            summary={"upstream_id": task.id, "task_id": task.task_id, "service_instance_id": task.service_instance_id,
                     "status": task.status, "error_class": task.error_class, "duration_ms": task.duration_ms,
                     "trace_id": task.trace_id, "collected_at": collected_at.isoformat()},
            provenance=task.status_provenance, claim=f"LayerTrace task {task.task_id} {task.status}",
        )
    await session.flush()
    await record_source_success(session, source_type="layertrace", source_instance=client.base_url, project=project,
                                received=imported, observed_at=collected_at)
    return {"ok": True, "imported": imported, "upstream_mode": status.mode,
            "upstream_sources": [s.type for s in status.sources]}
