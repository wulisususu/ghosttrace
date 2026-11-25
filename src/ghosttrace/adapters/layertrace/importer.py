# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Import LayerTrace facts as *referenced evidence* (never as GhostTrace native incidents).

Each imported row keeps the upstream id, collection time, instance identity and
the ``layertrace`` source label (PRD §5.1 step 2). LayerTrace incidents and
diagnoses become evidence GhostTrace diagnoses may cite; they are not copied
into GhostTrace's incident table.

A sync reads the whole upstream snapshot first (bounded pagination) and only
then writes, so a failure part-way through (timeout, 5xx, contract violation)
writes nothing. Writes are serialised per database with a transaction-scoped
advisory lock so two concurrent syncs cannot insert the same ``source_ref``.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from ghosttrace._vendor.layertrace.packages.contracts.schemas import (
    DiagnosisOut,
    IncidentSummary,
    TaskRunOut,
)
from ghosttrace.adapters.layertrace.client import LayerTraceClient, LayerTraceError
from ghosttrace.config import get_settings
from ghosttrace.db.models import Evidence, Project
from ghosttrace.ingestion.sources import record_source_error, record_source_success

_SYNC_LOCK_KEY = 0x47_54_4C_54  # "GTLT"


def incident_source_ref(incident_id: str, revision: int, state: str) -> str:
    # State is part of the key: a state change without a new diagnosis revision is a new observation.
    return f"layertrace:incident:{incident_id}:rev:{revision}:state:{state}"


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
    await session.flush()
    return True


async def _fetch(client: LayerTraceClient, *, limit: int, max_pages: int) -> dict[str, Any]:
    stage = "status"
    try:
        status = await client.status()
        stage = "incidents"
        incidents: list[IncidentSummary] = []
        truncated: list[str] = []
        cursor: str | None = None
        for _ in range(max_pages):
            page = await client.incidents(limit=limit, cursor=cursor)
            incidents.extend(page.items)
            cursor = page.next_cursor
            if not cursor:
                break
        if cursor:
            truncated.append("incidents")
        stage = "tasks"
        tasks: list[TaskRunOut] = []
        cursor = None
        for _ in range(max_pages):
            task_page = await client.tasks(limit=limit, cursor=cursor)
            tasks.extend(task_page.items)
            cursor = task_page.next_cursor
            if not cursor:
                break
        if cursor:
            truncated.append("tasks")
        stage = "diagnoses"
        diagnoses: dict[str, list[DiagnosisOut]] = {}
        for inc in incidents:
            diagnoses[inc.id] = await client.diagnoses(inc.id)
    except LayerTraceError as exc:
        exc.stage = stage
        raise
    return {"status": status, "incidents": incidents, "tasks": tasks, "diagnoses": diagnoses,
            "truncated": truncated}


async def sync_snapshot(session: AsyncSession, project: Project, client: LayerTraceClient, *, limit: int = 50,
                        max_pages: int | None = None) -> dict[str, Any]:
    collected_at = datetime.now(UTC)
    pages = max_pages if max_pages is not None else get_settings().layertrace_max_pages
    try:
        snap = await _fetch(client, limit=limit, max_pages=pages)
    except LayerTraceError as exc:
        stage = exc.stage or "status"
        await record_source_error(session, source_type="layertrace", source_instance=client.base_url,
                                  code=exc.kind, summary=f"{stage}: {exc}")
        return {"ok": False, "error": exc.kind, "stage": stage}

    if session.get_bind().dialect.name == "postgresql":
        await session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _SYNC_LOCK_KEY})
    imported = 0
    status = snap["status"]
    # IncidentSummary carries no provenance; an upstream running in replay mode only holds replayed facts.
    incident_provenance = "replayed" if status.mode == "replay" else "observed"
    async with session.begin_nested():
        for inc in snap["incidents"]:
            diagnoses = snap["diagnoses"].get(inc.id, [])
            latest = diagnoses[-1] if diagnoses else None
            top = latest.candidates[0] if latest and latest.candidates else None
            imported += await _upsert_evidence(
                session, project, source_ref=incident_source_ref(inc.id, latest.revision if latest else 0, inc.state),
                kind="layertrace_incident", start=inc.first_seen, end=inc.last_seen,
                summary={"upstream_id": inc.id, "fingerprint": inc.fingerprint, "state": inc.state,
                         "severity": inc.severity, "collected_at": collected_at.isoformat(),
                         "revision": latest.revision if latest else 0,
                         "top_candidate": top.model_dump() if top else None,
                         "missing_evidence": latest.missing_evidence if latest else [],
                         "upstream_mode": status.mode},
                provenance=incident_provenance,
                claim=f"LayerTrace incident {inc.id} ({inc.severity}, {inc.state})"
                      + (f": top candidate {top.rule_id} {top.support_level}" if top else ""),
            )
        for task in snap["tasks"]:
            imported += await _upsert_evidence(
                session, project, source_ref=f"layertrace:task:{task.id}:{task.status}",
                kind="layertrace_task", start=task.started_at, end=task.ended_at or task.started_at,
                summary={"upstream_id": task.id, "task_id": task.task_id,
                         "service_instance_id": task.service_instance_id,
                         "status": task.status, "error_class": task.error_class, "duration_ms": task.duration_ms,
                         "trace_id": task.trace_id, "collected_at": collected_at.isoformat()},
                provenance=task.status_provenance, claim=f"LayerTrace task {task.task_id} {task.status}",
            )
    await record_source_success(session, source_type="layertrace", source_instance=client.base_url, project=project,
                                received=imported, observed_at=collected_at)
    result: dict[str, Any] = {"ok": True, "imported": imported, "upstream_mode": status.mode,
                              "upstream_sources": [s.type for s in status.sources],
                              "seen": {"incidents": len(snap["incidents"]), "tasks": len(snap["tasks"])}}
    if snap["truncated"]:
        result["truncated"] = snap["truncated"]
    return result
