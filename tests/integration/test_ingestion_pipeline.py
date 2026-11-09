# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Real target spans/events → OTLP protobuf / LayerTrace batch → GhostTrace ingestion."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from ghosttrace._vendor.layertrace.packages.contracts.schemas import EventBatch
from ghosttrace.db.models import Event, Relationship, Resource, SecurityEvent, SourceStatus, TaskRun
from ghosttrace.ingestion.service import IngestionService
from ghosttrace.ingestion.sources import sweep_staleness
from ghosttrace.projects import ensure_default_project
from tests.support.target_harness import target_harness, tool_then_answer

pytestmark = [pytest.mark.pg, pytest.mark.integration]


@pytest.fixture(scope="session")
def lab_db(pg_server) -> str:  # type: ignore[no-untyped-def]
    return pg_server.create_database("gt_ingest_lab")


async def test_successful_order_query_is_ingested_with_topology(session, lab_db, tmp_path) -> None:
    project = await ensure_default_project(session)
    service = IngestionService()
    async with target_harness(lab_db, tmp_path) as target:
        reply = await target.chat(tool_then_answer("get_order", {"order_id": 1001}), "order 1001?")
        assert reply["status"] == "succeeded"
        otlp = target.otlp_protobuf()
        native = EventBatch(schema_version="1.0", events=target.events.drain())
    out = await service.ingest_otlp(session, project, otlp, "application/x-protobuf")
    assert out.accepted > 0 and reply["trace_id"] in out.trace_ids
    native_out = await service.ingest_native(session, project, native)
    assert native_out.accepted == len(native.events) and native_out.unresolved == 0
    await session.flush()

    # Second delivery is idempotent.
    again = await service.ingest_otlp(session, project, otlp, "application/x-protobuf")
    assert again.accepted == 0 and again.duplicate > 0

    kinds = {r.kind for r in (await session.execute(select(Resource))).scalars()}
    assert {"service", "service_instance"} <= kinds
    deps = (await session.execute(select(Relationship).where(Relationship.type == "depends_on"))).scalars().all()
    names = {}
    for res in (await session.execute(select(Resource))).scalars():
        names[res.id] = res.source_id
    pairs = {(names[d.from_id].split("@")[0], names[d.to_id].split("@")[0]) for d in deps}
    assert ("support-agent", "order-mcp") in pairs and ("order-mcp", "order-api") in pairs

    task = (await session.execute(select(TaskRun).where(TaskRun.task_id == reply["task_id"]))).scalar_one()
    assert task.status == "succeeded" and task.trace_id == reply["trace_id"]
    sec = (await session.execute(select(SecurityEvent))).scalars().all()
    assert sec and sec[0].decision == "allow" and sec[0].executed is True and sec[0].trace_id == reply["trace_id"]
    src = {(s.source_type, s.state) for s in (await session.execute(select(SourceStatus))).scalars()}
    assert ("otel", "healthy") in src and ("task_events", "healthy") in src


async def test_code_exception_produces_stack_http_and_tool_failure_events(session, lab_db, tmp_path, monkeypatch) -> None:
    from support_target.order_api import repository

    def faulty_view(row):  # same failure shape as GT-F001 (missing key)
        return {"shipping_status": row["shipping_status"]}

    project = await ensure_default_project(session)
    async with target_harness(lab_db, tmp_path) as target:
        monkeypatch.setattr(repository, "build_order_view", faulty_view)
        reply = await target.chat(tool_then_answer("get_order", {"order_id": 1001}), "order 1001?")
        otlp = target.otlp_protobuf()
    await IngestionService().ingest_otlp(session, project, otlp, "application/x-protobuf")
    rows = (await session.execute(select(Event).where(Event.trace_id == reply["trace_id"]))).scalars().all()
    by_type: dict[str, list[Event]] = {}
    for row in rows:
        by_type.setdefault(row.type, []).append(row)
    exc = by_type["exception.recorded"][0]
    assert exc.payload["exception_type"] == "KeyError"
    assert any(f["function"] == "faulty_view" for f in exc.payload["stack_frames"])
    assert by_type["http.request.failed"][0].payload["http_status"] == 500
    tool_failed = by_type["tool.failed"][0]
    assert tool_failed.payload["tool_name"] == "get_order" and tool_failed.payload["http_status"] == 500
    assert all(r.resource_id is not None for r in rows)
    assert all("prompt" not in json.dumps(r.payload) for r in rows)


async def test_staleness_sweep_and_data_gap(session, lab_db, tmp_path, settings) -> None:
    project = await ensure_default_project(session)
    async with target_harness(lab_db, tmp_path) as target:
        await target.chat(tool_then_answer("track_shipping", {"order_id": 1001}), "where?")
        otlp = target.otlp_protobuf()
    past = datetime.now(UTC) - timedelta(seconds=settings.ghosttrace_disconnected_after_seconds + 5)
    await IngestionService().ingest_otlp(session, project, otlp, "application/x-protobuf", received_at=past)
    changes = await sweep_staleness(session)
    assert any(c["to"] == "unavailable" for c in changes)
    row = (await session.execute(select(SourceStatus).where(SourceStatus.source_type == "otel"))).scalar_one()
    assert row.state == "unavailable"
    async with target_harness(lab_db, tmp_path) as target:
        await target.chat(tool_then_answer("track_shipping", {"order_id": 1001}), "again")
        otlp2 = target.otlp_protobuf()
    await IngestionService().ingest_otlp(session, project, otlp2, "application/x-protobuf")
    await session.refresh(row)
    assert row.state == "healthy" and row.data_gaps and row.data_gaps[-1]["reason"].startswith("no data")


async def test_out_of_order_batches_never_move_last_seen_backwards(session) -> None:
    """Exporters deliver batches out of order; the older batch must not violate
    CHECK first_seen <= last_seen (seen as an OTLP 500 on the first real lab run)."""
    from ghosttrace.ingestion.otlp import ServiceIdentity

    project = await ensure_default_project(session)
    identity = ServiceIdentity(service="ooo-svc", instance_id="ooo-svc@c1", container_id="c" * 64,
                               process_start=None, attributes={})
    newer = datetime.now(UTC)
    older = newer - timedelta(seconds=30)
    service = IngestionService()
    await service.register_identity(session, project, identity, at=newer)
    await service.register_identity(session, project, identity, at=older)
    await session.flush()
    rows = (await session.execute(select(Resource).where(
        Resource.source_id.in_(["ooo-svc", "ooo-svc@c1", "c" * 64])))).scalars().all()
    assert {r.kind for r in rows} == {"service", "service_instance", "container"}
    assert all(r.first_seen <= r.last_seen and r.last_seen == newer for r in rows)
