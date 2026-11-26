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
    assert by_kind["layertrace_incident"].source_ref == f"layertrace:incident:{INC}:rev:1:state:open"
    assert last_probe()["ok"] is True
    again = await sync_snapshot(session, project, client)
    assert again["imported"] == 0  # idempotent by upstream id
    status_row = (await session.execute(select(SourceStatus).where(SourceStatus.source_type == "layertrace"))).scalar_one()
    assert status_row.state == "healthy"


async def test_permission_denied_is_recorded_not_hidden(session) -> None:
    project = await ensure_default_project(session)
    client = LayerTraceClient("http://layertrace.test", "lt-token", transport=transport({}, status=401))
    result = await sync_snapshot(session, project, client)
    assert result == {"ok": False, "error": "permission_denied", "stage": "status"}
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


# --- RL-04 defects G1–G6 and concurrent sync -------------------------------------------------------


def routed(payloads: dict[str, object], *, fail: dict[str, httpx.Response] | None = None) -> httpx.MockTransport:
    """Serve ``payloads`` by path (and ``path?cursor=x`` for later pages); ``fail`` overrides a path."""

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if fail and path in fail:
            return fail[path]
        cursor = request.url.params.get("cursor")
        key = f"{path}?cursor={cursor}" if cursor else path
        return httpx.Response(200, json=payloads[key])

    return httpx.MockTransport(handler)


async def _evidence_count(session) -> int:  # type: ignore[no-untyped-def]
    return len((await session.execute(select(Evidence.id))).scalars().all())


async def test_non_json_success_is_a_contract_violation() -> None:
    def html(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"<html>proxy login</html>", headers={"content-type": "text/html"})

    client = LayerTraceClient("http://layertrace.test", "lt-token", transport=httpx.MockTransport(html))
    with pytest.raises(LayerTraceError) as exc:
        await client.status()
    assert exc.value.kind == "contract_violation" and last_probe()["state"] == "contract_violation"


async def test_contract_violation_detail_omits_upstream_values() -> None:
    bad = upstream_payloads()
    bad["/api/v1/tasks"] = {"items": [{"id": "t1", "task_id": "secret-customer-42", "status": "leaked-value"}]}
    client = LayerTraceClient("http://layertrace.test", "lt-token", transport=transport(bad))
    with pytest.raises(LayerTraceError):
        await client.tasks()
    error = last_probe()["error"]
    assert "items.0.status" in error and "TaskRunPage" in error
    assert "secret-customer-42" not in error and "leaked-value" not in error


async def test_base_url_with_credentials_is_refused() -> None:
    with pytest.raises(ValueError, match="must not embed credentials"):
        LayerTraceClient("http://user:pw@layertrace.test", "lt-token")


@pytest.mark.parametrize("failure", [
    httpx.Response(503, json={"code": "unavailable"}),
    httpx.Response(200, content=b"not json"),
    httpx.Response(200, json={"unexpected": True}),
])
async def test_failure_while_reading_diagnoses_writes_nothing(session, failure: httpx.Response) -> None:
    project = await ensure_default_project(session)
    client = LayerTraceClient("http://layertrace.test", "lt-token", transport=routed(
        upstream_payloads(), fail={f"/api/v1/incidents/{INC}/diagnoses": failure}))
    result = await sync_snapshot(session, project, client)
    assert result["ok"] is False and result["stage"] == "diagnoses"
    assert result["error"] in ("degraded", "contract_violation")
    assert await _evidence_count(session) == 0  # tasks were fetched but nothing is written
    row = (await session.execute(select(SourceStatus).where(SourceStatus.source_type == "layertrace"))).scalar_one()
    assert row.error_code == result["error"] and row.error_summary.startswith("diagnoses:")


async def test_connection_refused_is_unavailable_and_writes_nothing(session) -> None:
    def refused(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    project = await ensure_default_project(session)
    client = LayerTraceClient("http://layertrace.test", "lt-token", transport=httpx.MockTransport(refused))
    assert await sync_snapshot(session, project, client) == {"ok": False, "error": "unavailable", "stage": "status"}
    assert await _evidence_count(session) == 0


def paged_payloads() -> dict[str, object]:
    base = upstream_payloads()
    first = IncidentPage.model_validate(base["/api/v1/incidents"]).model_dump(mode="json")
    other = "99999999-2222-3333-4444-555555555555"
    second = {**first, "items": [{**first["items"][0], "id": other, "fingerprint": "fp2"}], "next_cursor": None}
    first["next_cursor"] = "page-2"
    tasks_first = dict(base["/api/v1/tasks"])  # type: ignore[call-overload]
    tasks_second = {"items": [{**tasks_first["items"][0], "id": "t2", "task_id": "task-2"}], "next_cursor": None}
    tasks_first["next_cursor"] = "page-2"
    return {**base, "/api/v1/incidents": first, "/api/v1/incidents?cursor=page-2": second,
            f"/api/v1/incidents/{other}/diagnoses": [], "/api/v1/tasks": tasks_first,
            "/api/v1/tasks?cursor=page-2": tasks_second}


async def test_sync_follows_next_cursor(session) -> None:
    project = await ensure_default_project(session)
    client = LayerTraceClient("http://layertrace.test", "lt-token", transport=routed(paged_payloads()))
    result = await sync_snapshot(session, project, client)
    assert result["ok"] and result["imported"] == 4 and result["seen"] == {"incidents": 2, "tasks": 2}
    assert "truncated" not in result


async def test_page_limit_is_reported_not_silent(session) -> None:
    project = await ensure_default_project(session)
    client = LayerTraceClient("http://layertrace.test", "lt-token", transport=routed(paged_payloads()))
    result = await sync_snapshot(session, project, client, max_pages=1)
    assert result["ok"] and result["imported"] == 2 and result["truncated"] == ["incidents", "tasks"]


async def test_state_change_without_new_revision_is_reimported(session) -> None:
    project = await ensure_default_project(session)
    payloads = upstream_payloads()
    client = LayerTraceClient("http://layertrace.test", "lt-token", transport=routed(payloads))
    assert (await sync_snapshot(session, project, client))["imported"] == 2
    page = dict(payloads["/api/v1/incidents"])  # type: ignore[call-overload]
    page["items"] = [{**page["items"][0], "state": "resolved"}]
    payloads["/api/v1/incidents"] = page
    again = await sync_snapshot(session, project, client)
    assert again["imported"] == 1  # only the incident changed; the task row is unchanged
    states = sorted(r.summary["state"] for r in (await session.execute(
        select(Evidence).where(Evidence.kind == "layertrace_incident"))).scalars().all())
    assert states == ["open", "resolved"]  # append-only: the earlier observation is kept


async def test_concurrent_syncs_do_not_duplicate(engine) -> None:
    import asyncio

    from sqlalchemy.ext.asyncio import async_sessionmaker

    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as s0:
        await ensure_default_project(s0)
        await s0.commit()

    async def one() -> int:
        async with maker() as s:
            project = await ensure_default_project(s)
            client = LayerTraceClient("http://layertrace.test", "lt-token", transport=routed(upstream_payloads()))
            result = await sync_snapshot(s, project, client)
            await s.commit()
            return int(result["imported"])

    counts = await asyncio.gather(one(), one(), one())
    assert sorted(counts) == [0, 0, 2]
    async with maker() as s:
        refs = (await s.execute(select(Evidence.source_ref))).scalars().all()
    assert len(refs) == len(set(refs)) == 2


async def test_live_status_comes_from_persisted_source_status(session, settings, monkeypatch) -> None:
    from ghosttrace.adapters.layertrace import client as client_module
    from ghosttrace.config import set_settings
    from ghosttrace.ingestion.sources import sweep_staleness
    from ghosttrace.integrations_status import integration_statuses

    set_settings(settings.model_copy(update={"layertrace_enabled": True,
                                             "layertrace_base_url": "http://layertrace.test/"}))

    async def live() -> tuple[str, dict]:  # type: ignore[type-arg]
        item = {i.name: i for i in await integration_statuses(session)}["layertrace_live"]
        return item.status, item.detail

    assert (await live())[0] == "disconnected"  # never synced
    project = await ensure_default_project(session)
    ok = LayerTraceClient("http://layertrace.test", "lt-token", transport=transport(upstream_payloads()))
    assert (await sync_snapshot(session, project, ok))["ok"]
    monkeypatch.setattr(client_module, "_LAST_PROBE", None)  # simulate a process restart
    status, detail = await live()
    assert status == "connected" and detail["probe"] is None and detail["last_success_at"]

    def refused(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    down = LayerTraceClient("http://layertrace.test", "lt-token", transport=httpx.MockTransport(refused))
    await sync_snapshot(session, project, down)
    assert (await live())[0] == "disconnected"

    later = datetime.now(UTC) + timedelta(seconds=settings.ghosttrace_stale_after_seconds + 1)
    await sweep_staleness(session, now=later)
    assert (await live())[0] == "stale"
    result = await sync_snapshot(session, project, ok)  # upstream back
    assert result["ok"]
    status, detail = await live()
    assert status == "connected" and detail["data_gaps"] == 1
