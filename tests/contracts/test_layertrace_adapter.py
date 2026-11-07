# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""LayerTrace adapter contract tests.

Responses are produced from LayerTrace's own published Pydantic response models
(vendored ``packages/contracts/schemas.py``) so the adapter is checked against
the real contract. These are contract tests with a mocked transport — they do
NOT prove connectivity to a running LayerTrace (tracked in remote-lab-pending).
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select

from ghosttrace._vendor.layertrace.packages.contracts.schemas import (
    DiagnosisCandidate,
    DiagnosisOut,
    IncidentPage,
    IncidentSummary,
    SourceStatusOut,
    StatusResponse,
    TaskRunOut,
    TaskRunPage,
)
from ghosttrace.adapters.layertrace.client import LayerTraceClient, LayerTraceError, last_probe
from ghosttrace.adapters.layertrace.importer import sync_snapshot
from ghosttrace.db.models import Evidence, SourceStatus
from ghosttrace.projects import ensure_default_project

pytestmark = [pytest.mark.pg]
T0 = datetime(2026, 11, 7, 10, 0, tzinfo=UTC)
INC = "11111111-2222-3333-4444-555555555555"


def upstream_payloads() -> dict[str, object]:
    status = StatusResponse(generated_at=T0, mode="lab", unresolved_count=0, diagnosis_error_count=0, sources=[SourceStatusOut(
        type="probe", instance="vm-1", state="healthy", unresolved_count=0, dropped_count=0)])
    incidents = IncidentPage(items=[IncidentSummary(id=INC, fingerprint="fp", state="open", severity="P2",
                                                    first_seen=T0, last_seen=T0 + timedelta(seconds=30), alert_count=2)],
                             raw_alert_count=2, incident_count=1, notification_count=0)
    diagnoses = [DiagnosisOut(id="d1", incident_id=INC, revision=1, candidates=[DiagnosisCandidate(
        rule_id="R3", title="Agent 工具调用失败", support_level="high", supporting=["e1"], contradicting=[],
        missing=[], recommendations=["x"], verification=["y"])], supporting_evidence_ids=["e1"],
        contradicting_evidence_ids=[], missing_evidence=[], observed_impact={}, potential_impact={},
        rule_versions={"R3": "1.0.0"}, time_confidence="trusted", created_at=T0)]
    tasks = TaskRunPage(items=[TaskRunOut(id="t1", task_id="task-1", service_instance_id="si-1", started_at=T0,
                                          ended_at=T0 + timedelta(seconds=2), status="failed", status_provenance="observed",
                                          error_class="tool_http_503", duration_ms=2000)])
    return {
        "/api/v1/status": status.model_dump(mode="json"),
        "/api/v1/incidents": incidents.model_dump(mode="json"),
        f"/api/v1/incidents/{INC}/diagnoses": [d.model_dump(mode="json") for d in diagnoses],
        "/api/v1/tasks": tasks.model_dump(mode="json"),
    }


def transport(payloads: dict[str, object], *, status: int = 200) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer lt-token"
        if status != 200:
            return httpx.Response(status, json={"code": "x"})
        return httpx.Response(200, content=json.dumps(payloads[request.url.path]).encode(),
                              headers={"content-type": "application/json"})

    return httpx.MockTransport(handler)


async def test_sync_imports_referenced_evidence_with_upstream_ids(session) -> None:
    project = await ensure_default_project(session)
    client = LayerTraceClient("http://layertrace.test", "lt-token", transport=transport(upstream_payloads()))
    result = await sync_snapshot(session, project, client)
    assert result["ok"] and result["imported"] == 2 and result["upstream_mode"] == "lab"
    rows = (await session.execute(select(Evidence))).scalars().all()
    by_kind = {r.kind: r for r in rows}
    assert by_kind["layertrace_incident"].summary["upstream_id"] == INC
    assert by_kind["layertrace_incident"].summary["top_candidate"]["rule_id"] == "R3"
    assert by_kind["layertrace_task"].source_ref == "layertrace:task:t1:failed"
    assert last_probe()["ok"] is True
    again = await sync_snapshot(session, project, client)
    assert again["imported"] == 0  # idempotent by upstream id
    status_row = (await session.execute(select(SourceStatus).where(SourceStatus.source_type == "layertrace"))).scalar_one()
    assert status_row.state == "healthy"


async def test_permission_denied_is_recorded_not_hidden(session) -> None:
    project = await ensure_default_project(session)
    client = LayerTraceClient("http://layertrace.test", "lt-token", transport=transport({}, status=401))
    result = await sync_snapshot(session, project, client)
    assert result == {"ok": False, "error": "permission_denied"}
    assert last_probe()["state"] == "permission_denied"
    row = (await session.execute(select(SourceStatus).where(SourceStatus.source_type == "layertrace"))).scalar_one()
    assert row.state == "degraded" and row.error_code == "permission_denied"


async def test_contract_violation_is_rejected() -> None:
    bad = upstream_payloads()
    bad["/api/v1/tasks"] = {"items": [{"id": "t1"}]}
    client = LayerTraceClient("http://layertrace.test", "lt-token", transport=transport(bad))
    with pytest.raises(LayerTraceError) as exc:
        await client.tasks()
    assert exc.value.kind == "contract_violation" and last_probe()["state"] == "contract_violation"


async def test_timeout_marks_unavailable() -> None:
    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    client = LayerTraceClient("http://layertrace.test", "lt-token", transport=httpx.MockTransport(slow))
    with pytest.raises(LayerTraceError) as exc:
        await client.status()
    assert exc.value.kind == "unavailable" and last_probe()["ok"] is False
