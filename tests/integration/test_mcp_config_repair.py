# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""MCP configuration repair, server side (spec ``mcp-config-repair``).

A real GT-F002-shaped failure: the lab repository's ``deploy/lab.env`` points the Order MCP server
at a port nothing listens on; the MCP server's real ``call_api`` reports the refusal and its spans
reach GhostTrace through OTLP. From there: R11 diagnosis locates the declaring line, the manifest
replays the failed tool call, a human config patch passes the same gates as a code patch, and the
verification job carries the MCP replay and the scenario's tests. Runner results are fed to the
hooks directly (code-path test); the real sandbox run is task 7 on the lab host.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select

from ghosttrace.db.models import Job, LabExperiment, Target
from ghosttrace.lab.repository import init_lab_repo
from ghosttrace.runner.dispatch import RESULT_HOOKS
from ghosttrace.runner.protocol import EnvironmentReport, RunnerResult, RunOutcome
from ghosttrace.worker.main import drain
from tests.conftest import AUTH
from tests.integration.test_incident_detection import push
from tests.support.attested import mark_attested
from tests.support.target_harness import TARGET_SOURCE, target_harness, tool_then_answer

pytestmark = [pytest.mark.pg, pytest.mark.integration]
FAULT = TARGET_SOURCE / "faults" / "GT-F002" / "fault.patch"
CONFIG_FIX = """diff --git a/deploy/lab.env b/deploy/lab.env
--- a/deploy/lab.env
+++ b/deploy/lab.env
@@ -1,4 +1,4 @@
 # Support lab service wiring (part of the authorized lab repository; config faults patch this file)
-SUPPORT_ORDER_API_URL=http://order-api:8199
+SUPPORT_ORDER_API_URL=http://order-api:8101
 SUPPORT_MCP_URL=http://order-mcp:8102/mcp
 SUPPORT_AGENT_URL=http://support-agent:8103
"""


@pytest.fixture(scope="session")
def lab_db(pg_server) -> str:  # type: ignore[no-untyped-def]
    return pg_server.create_database("gt_mcp_config_lab")


async def refused_mcp_incident(api, session, lab_db, tmp_path, settings, *, experiment: bool = True):  # type: ignore[no-untyped-def]
    from support_target.order_mcp.server import build_server

    repo = init_lab_repo(TARGET_SOURCE, settings.lab_repo_path)
    faulty = repo.commit_patch(FAULT.read_text(), "lab fault GT-F002")
    async with target_harness(lab_db, tmp_path) as target:
        wrong = target.settings.model_copy(update={"order_api_url": "http://order-api:8199"})

        def refused() -> httpx.AsyncClient:  # what httpx raises when nothing listens on the port
            def handler(request: httpx.Request) -> httpx.Response:
                raise httpx.ConnectError("[Errno 111] Connection refused", request=request)
            return httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url=wrong.order_api_url)

        target.mcp = build_server(wrong, client_factory=refused)
        await target.chat(tool_then_answer("track_shipping", {"order_id": 1001}), "where is my parcel?")
        await target.chat(tool_then_answer("track_shipping", {"order_id": 1001}), "still nothing?", session="sess-h2")
        await push(api, target)
    t = (await session.execute(select(Target))).scalar_one()
    if experiment:  # the running Fault Lab experiment whose catalogue entry declares the tool call
        session.add(LabExperiment(target_id=t.id, scenario_id="GT-F002", ttl_seconds=180, status="running",
                                  deadline=datetime.now(UTC) + timedelta(minutes=3), execution_mode="real",
                                  created_by="test-operator", inject_result={"faulty_commit": faulty}))
    await session.commit()
    inc = (await api.get("/api/v1/incidents", headers=AUTH["viewer"])).json()["items"][0]
    assert inc["category"] == "dependency.connection_refused"
    return inc, repo, faulty


async def diagnose(api, inc) -> dict:  # type: ignore[no-untyped-def,type-arg]
    r = await api.post(f"/api/v1/incidents/{inc['id']}/diagnoses", json={"use_llm": False},
                       headers={**AUTH["operator"], "Idempotency-Key": f"d-{uuid.uuid4().hex[:12]}"})
    assert r.status_code == 202, r.text
    await drain()
    return (await api.get(f"/api/v1/incidents/{inc['id']}/diagnoses", headers=AUTH["viewer"])).json()[0]  # type: ignore[no-any-return]


async def test_r11_points_at_the_line_that_declares_the_refused_address(api, session, lab_db, tmp_path, settings) -> None:
    inc, repo, faulty = await refused_mcp_incident(api, session, lab_db, tmp_path, settings)
    diag = await diagnose(api, inc)
    top = diag["hypotheses"][0]
    assert top["rule_id"] == "R11" and diag["category"] == "dependency.connection_refused"
    loc = top["code_location"]
    assert loc["file"] == "deploy/lab.env" and loc["authorized"] is True and loc["matched"] == "order-api:8199"
    assert repo.show(faulty, "deploy/lab.env").splitlines()[loc["line"] - 1] == "SUPPORT_ORDER_API_URL=http://order-api:8199"
    assert diag["status"] == "ready_for_reproduction"


async def test_the_failed_tool_call_is_replayed_and_a_config_patch_is_verified_through_mcp(
        api, session, lab_db, tmp_path, settings) -> None:
    inc, repo, faulty = await refused_mcp_incident(api, session, lab_db, tmp_path, settings)
    diag = await diagnose(api, inc)
    r = await api.post(f"/api/v1/incidents/{inc['id']}/reproductions", json={},
                       headers={**AUTH["operator"], "Idempotency-Key": "rp-mcp-000001"})
    assert r.status_code == 202, r.text
    rjob = await session.get(Job, uuid.UUID(r.json()["job_id"]))
    manifest = rjob.payload["manifest"]
    assert manifest["input"] == {"kind": "mcp_tool", "service": "order-mcp", "tool": "track_shipping",
                                 "arguments": {"order_id": 1001, "customer_key": "demo-ada"},
                                 "identity_ref": "seed:demo-ada"}
    assert manifest["expected_failure"]["route"] == "mcp:track_shipping"
    assert manifest["expected_failure"]["exception_type"] == "connection_refused"
    assert manifest["source_commit"] == faulty

    runs = [RunOutcome(run_index=i, route="mcp:track_shipping", exception_type="connection_refused", exit_code=2,
                       duration_ms=5) for i in range(int(manifest["runs"]))]
    env = EnvironmentReport(source_commit=faulty, image_digest="sha256:" + "c" * 64, lock_digest=manifest.get("lock_digest"),
                            resource_limits={}, network="internal", runner_version="t")
    mark_attested(rjob)
    await RESULT_HOOKS["repro.run"](session, rjob, RunnerResult(execution_mode="real", status="succeeded", runs=runs,
                                                                environment=env), None)
    await session.commit()
    repro = (await api.get(f"/api/v1/reproductions/{r.json()['resource_id']}", headers=AUTH["viewer"])).json()
    assert repro["result"] == "reproduced" and repro["execution_mode"] == "real"

    # A one-line config fix passes the same gates (diff policy, clean apply, AI Aegis scan) as a code fix.
    patch = (await api.post(f"/api/v1/diagnoses/{diag['id']}/patches/manual", headers=AUTH["operator"],
                            json={"diff": CONFIG_FIX, "rationale": "point the MCP server at the Order API listener"})).json()
    assert patch["status"] == "proposed", patch.get("risk")
    assert patch["files"] == ["deploy/lab.env"]
    v = await api.post(f"/api/v1/patches/{patch['id']}/verifications",
                       headers={**AUTH["operator"], "Idempotency-Key": "vf-mcp-000001"})
    assert v.status_code == 202, v.text
    vjob = await session.get(Job, uuid.UUID(v.json()["job_id"]))
    assert vjob.payload["manifest"]["input"]["kind"] == "mcp_tool"
    assert vjob.payload["tests"]["failure_test"] == "faults/GT-F002/failure_test.py"
    assert vjob.payload["tests"]["verification_test"] == "faults/GT-F002/verification_test.py"


async def test_without_a_catalogue_entry_the_tool_call_is_not_replayed(api, session, lab_db, tmp_path, settings) -> None:
    inc, *_ = await refused_mcp_incident(api, session, lab_db, tmp_path, settings, experiment=False)
    await diagnose(api, inc)
    r = await api.post(f"/api/v1/incidents/{inc['id']}/reproductions", json={},
                       headers={**AUTH["operator"], "Idempotency-Key": "rp-mcp-noexp1"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "manifest_unavailable", r.text
    assert "telemetry redacts tool arguments" in r.json()["error"]["message"]


async def test_an_llm_patch_for_the_config_location_goes_through_the_same_gates(api, session, lab_db, tmp_path,
                                                                                settings) -> None:
    from tests.integration.test_rca_llm import completion, with_model

    inc, repo, faulty = await refused_mcp_incident(api, session, lab_db, tmp_path, settings)
    diag = await diagnose(api, inc)
    prompts: list[str] = []
    answers = [completion({"rationale": "the MCP server must use the port the Order API listens on", "diff": CONFIG_FIX})]

    def handler(request: httpx.Request) -> httpx.Response:
        prompts.append(request.content.decode())
        return answers.pop(0)

    with_model(settings, httpx.MockTransport(handler))
    r = await api.post(f"/api/v1/diagnoses/{diag['id']}/patches", headers={**AUTH["operator"], "Idempotency-Key": "patch-mcp-001"})
    assert r.status_code == 202, r.text
    assert (await drain())[0]["status"] == "succeeded"
    p = (await api.get(f"/api/v1/incidents/{inc['id']}/patches", headers=AUTH["viewer"])).json()[0]
    assert p["status"] == "proposed" and p["files"] == ["deploy/lab.env"] and p["source_commit"] == faulty
    assert p["model_provenance"]["generated_by"] == "llm"
    basis = p["model_provenance"]["diagnosis_basis"]
    assert basis["source"] == "rules" and basis["code_location"]["file"] == "deploy/lab.env"
    # The model saw the configuration at the cited location, as untrusted data.
    assert "CODE LOCATION: deploy/lab.env:2" in prompts[0] and "order-api:8199" in prompts[0]
    assert repo.head() == faulty  # validation never touches the lab repository


async def test_a_refused_tool_recovers_only_when_that_tool_succeeds(api, session, lab_db, tmp_path, settings) -> None:
    """spec console-approval-clarity, R9: another tool's success (or a health check) is not a recovery."""
    from ghosttrace.db.models import Alert, Event, Incident
    from ghosttrace.incidents.detection import process_recoveries

    inc, *_ = await refused_mcp_incident(api, session, lab_db, tmp_path, settings)
    incident = await session.get(Incident, uuid.UUID(inc["id"]))
    primary = (await session.execute(select(Alert).where(Alert.fingerprint == incident.fingerprint,
                                                         Alert.parent_alert_id.is_(None)))).scalars().all()
    assert primary and all(a.rule_id == "R11" and a.state == "firing" for a in primary)

    def span(n: int, **payload: object) -> Event:
        return Event(event_id=f"mcp-success-{n}", tenant_id=primary[0].tenant_id, project_id=primary[0].project_id,
                     resource_id=primary[0].resource_id, type="span.ended", occurred_at=datetime.now(UTC),
                     observed_at=datetime.now(UTC), payload={"span_kind": "server", "http_status": 200, **payload},
                     source="otel:order-mcp", provenance="observed", trace_id=f"{n:032x}", service="order-mcp")

    other = [span(1, tool_name="get_order"), span(2, url_path="/health")]
    session.add_all(other)
    await session.flush()
    await process_recoveries(session, other)
    assert all(a.state == "firing" for a in primary)
    same = span(3, tool_name="track_shipping")
    session.add(same)
    await session.flush()
    await process_recoveries(session, [same])
    assert all(a.state == "resolved" and a.annotations["recovery_operation"] == "tool:track_shipping" for a in primary)
