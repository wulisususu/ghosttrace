# SPDX-License-Identifier: Apache-2.0
# Provenance: original
from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ghosttrace.api.auth import Principal, require_role
from ghosttrace.api.deps import decode_cursor_safe, encode_cursor
from ghosttrace.api.errors import api_error
from ghosttrace.contracts.api import Page, SpanOut, TaskOut, TraceOut
from ghosttrace.db.models import Event, Resource, TaskRun
from ghosttrace.db.session import get_session
from ghosttrace.projects import ensure_default_project, project_uuid

router = APIRouter(prefix="/api/v1", tags=["tasks"])


async def _task_out(session: AsyncSession, task: TaskRun) -> TaskOut:
    res = await session.get(Resource, task.service_instance_id)
    return TaskOut(task_id=task.task_id, trace_id=task.trace_id, status=task.status,
                   service_instance=res.source_id if res else None, started_at=task.started_at,
                   ended_at=task.ended_at, duration_ms=task.duration_ms, error_class=task.error_class,
                   provenance=task.status_provenance)


@router.get("/tasks", response_model=Page[TaskOut])
async def list_tasks(
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("viewer"))],
    status: str | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: str | None = None,
) -> Page[TaskOut]:
    await ensure_default_project(session)
    pid = await project_uuid(session, principal.project_id)
    query = select(TaskRun).where(TaskRun.project_id == pid)
    if status:
        query = query.where(TaskRun.status == status)
    decoded = decode_cursor_safe(cursor)
    if decoded:
        ts = datetime.fromisoformat(decoded[0])
        query = query.where(or_(TaskRun.started_at < ts, and_(TaskRun.started_at == ts, TaskRun.task_id < decoded[1])))
    rows = list((await session.execute(query.order_by(TaskRun.started_at.desc(), TaskRun.task_id.desc())
                                       .limit(limit + 1))).scalars())
    nxt = encode_cursor(rows[limit - 1].started_at.isoformat(), rows[limit - 1].task_id) if len(rows) > limit else None
    return Page[TaskOut](items=[await _task_out(session, r) for r in rows[:limit]], next_cursor=nxt)


async def build_trace(session: AsyncSession, project_id, trace_id: str) -> TraceOut:  # type: ignore[no-untyped-def]
    events = (await session.execute(select(Event).where(Event.project_id == project_id, Event.trace_id == trace_id)
                                    .order_by(Event.occurred_at))).scalars().all()
    if not events:
        raise api_error(404, "not_found", "trace not found")
    exceptions: dict[str, list[dict]] = {}  # type: ignore[type-arg]
    for e in events:
        if e.type == "exception.recorded" and e.span_id:
            exceptions.setdefault(e.span_id, []).append(
                {"event_id": str(e.id), "type": e.payload.get("exception_type"),
                 "message": e.payload.get("exception_message"), "frames": e.payload.get("stack_frames", [])})
    spans = []
    for e in events:
        if e.type != "span.ended":
            continue
        p = e.payload or {}
        spans.append(SpanOut(
            span_id=e.span_id or "", parent_span_id=e.parent_span_id, service=e.service, name=p.get("span_name", ""),
            kind=p.get("span_kind"), started_at=datetime.fromisoformat(p["started_at"]) if p.get("started_at") else None,
            ended_at=e.occurred_at, duration_ms=p.get("duration_ms"), status=p.get("status_code"),
            http_status=p.get("http_status"), tool_name=p.get("tool_name"), error_class=p.get("error_class"),
            event_id=e.id, source_type=e.source_type, exceptions=exceptions.get(e.span_id or "", []),
        ))
    spans.sort(key=lambda s: s.started_at or s.ended_at)
    task = (await session.execute(select(TaskRun).where(TaskRun.trace_id == trace_id))).scalar_one_or_none()
    others = [{"event_id": str(e.id), "type": e.type, "occurred_at": e.occurred_at.isoformat(), "service": e.service,
               "severity": e.severity, "source_type": e.source_type, "payload": e.payload}
              for e in events if e.type != "span.ended"]
    return TraceOut(trace_id=trace_id, task=await _task_out(session, task) if task else None, spans=spans, events=others)


@router.get("/tasks/{task_id}/trace", response_model=TraceOut)
async def task_trace(
    task_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("viewer"))],
) -> TraceOut:
    pid = await project_uuid(session, principal.project_id)
    task = (await session.execute(select(TaskRun).where(TaskRun.project_id == pid, TaskRun.task_id == task_id))).scalar_one_or_none()
    if task is None or not task.trace_id:
        raise api_error(404, "not_found", "task or its trace not found")
    return await build_trace(session, pid, task.trace_id)


@router.get("/traces/{trace_id}", response_model=TraceOut)
async def get_trace(
    trace_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("viewer"))],
) -> TraceOut:
    return await build_trace(session, await project_uuid(session, principal.project_id), trace_id)
