# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Approval, apply-to-lab and Fault Lab.

Where a *real* runner result is needed (verified verification, successful lab
apply) the result is fed to the domain hook directly to exercise the state
machine; this is a code-path test, not a claim that a sandbox ran.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update

from ghosttrace.db.models import (
    Approval,
    Incident,
    Job,
    LabApply,
    LabExperiment,
    PatchCandidate,
    Target,
    VerificationRun,
)
from ghosttrace.lab.experiments import enforce_deadlines
from ghosttrace.lab.repository import LabRepo
from ghosttrace.runner.dispatch import RESULT_HOOKS
from ghosttrace.runner.protocol import (
    ACCEPTANCE_STAGES,
    EnvironmentReport,
    LabAcceptanceReport,
    RecoveryReport,
    RunnerResult,
    RunOutcome,
    StageReport,
    TestRunReport,
)
from ghosttrace.worker.main import drain
from tests.conftest import AUTH
from tests.integration.test_repro_and_patch import FIX, diagnosed
from tests.integration.test_runner_protocol import agent
from tests.support.attested import mark_attested

pytestmark = [pytest.mark.pg, pytest.mark.integration]


@pytest.fixture(scope="session")
def lab_db(pg_server) -> str:  # type: ignore[no-untyped-def]
    return pg_server.create_database("gt_approval_lab")


def ok(n: int, selection: list[str]) -> TestRunReport:
    return TestRunReport(selection=selection, exit_code=0, passed=n, failed=0, errors=0, skipped=0, duration_ms=5)


def real_replays(manifest: dict) -> list[RunOutcome]:  # type: ignore[type-arg]
    """Replays as the real probe reports them: route, status and the top application frame."""

    n, sig, route = int(manifest["runs"]), manifest["expected_failure"], manifest["input"]["path"]
    frame_file = "/app/" + sig["top_frame_file"] if sig.get("top_frame_file") else None
    before = [RunOutcome(run_index=i, route=route, http_status=500, exception_type="KeyError",
                         top_frame_function="build_order_view", top_frame_file=frame_file, duration_ms=5)
              for i in range(n)]
    after = [RunOutcome(run_index=100 + i, route=route, http_status=200, duration_ms=5) for i in range(n)]
    return before + after


def real_env(sha: str, lock: str | None) -> EnvironmentReport:
    return EnvironmentReport(source_commit=sha, image_digest="sha256:" + "a" * 64,
                             baseline_image_digest="sha256:" + "b" * 64, lock_digest=lock,
                             resource_limits={"cpus": "1", "memory": "768m", "pids": "256"}, runner_version="test")


def real_verified_result(payload: dict) -> RunnerResult:  # type: ignore[type-arg]
    """A complete real verify.run result for exactly what the job asked (counts, tests, commit, lock)."""

    tests, manifest = payload["tests"], payload["manifest"]
    return RunnerResult(execution_mode="real", status="succeeded", runs=real_replays(manifest),
                        before=ok(1, ["/checks/" + tests["failure_test"]]),
                        after=ok(2, ["/checks/" + tests["verification_test"]]),
                        regression=ok(5, ["/checks/" + t for t in tests["regression_suite"]]),
                        environment=real_env(payload["baseline_sha"], manifest.get("lock_digest")))


def accepted_result(job: Job, *, failing: str | None = None, recovered: bool = True) -> RunnerResult:
    """A real lab.apply_patch report (ADR-0014): the three stages for exactly this job's commit/service.

    ``failing`` names the first stage that fails; the runner then reports its baseline redeploy.
    """

    p = job.payload
    stages: list[StageReport] = []
    for stage in ACCEPTANCE_STAGES:
        ok_ = stage != failing
        stages.append(StageReport(
            stage=stage, ok=ok_, duration_ms=7,
            detail={"commit": p["applied_commit"], "container_id": "c" * 64, "method": "docker_healthcheck"},
            tests=[ok(2, ["/checks/" + p["acceptance"]["tests"]["verification_test"]])]
            if stage == "business_recovered" else [],
            error=None if ok_ else f"{stage} check failed"))
        if not ok_:
            break
    recovery = None if failing is None else RecoveryReport(
        attempted=True, ok=recovered, commit=p["baseline_sha"],
        stages=[StageReport(stage="deployed", ok=True), StageReport(stage="health_verified", ok=recovered)],
        error=None if recovered else "baseline container unhealthy")
    report = LabAcceptanceReport(service=p["service"], commit=p["applied_commit"], stages=stages, recovery=recovery)
    if failing is None:
        return RunnerResult(execution_mode="real", status="succeeded", acceptance=report, lab={"applied": True})
    return RunnerResult(execution_mode="real", status="failed", acceptance=report,
                        error={"code": f"{failing}_failed", "stage": failing, "recovered": recovered})


async def _runner_job(session, apply_id: str) -> Job:  # type: ignore[no-untyped-def]
    """The lab.apply_patch runner job the saga dispatched."""

    row = await session.get(LabApply, uuid.UUID(apply_id))
    await session.refresh(row)
    assert row.status == "dispatched" and row.runner_job_id is not None, row.history
    job = await session.get(Job, row.runner_job_id)
    assert job is not None
    return job  # type: ignore[no-any-return]


async def verified_patch(api, session, lab_db, tmp_path, monkeypatch, settings):  # type: ignore[no-untyped-def]
    inc, diag, repo, baseline, faulty = await diagnosed(api, session, lab_db, tmp_path, monkeypatch, settings)
    repro = await api.post(f"/api/v1/incidents/{inc['id']}/reproductions", json={},
                           headers={**AUTH["operator"], "Idempotency-Key": f"rp-{uuid.uuid4().hex[:10]}"})
    rjob = await session.get(Job, uuid.UUID(repro.json()["job_id"]))
    manifest = rjob.payload["manifest"]
    real_repro = RunnerResult(execution_mode="real", status="succeeded", runs=real_replays(manifest)[:int(manifest["runs"])],
                              environment=real_env(manifest["source_commit"], manifest.get("lock_digest")))
    mark_attested(rjob)
    await RESULT_HOOKS["repro.run"](session, rjob, real_repro, None)
    await session.commit()
    patch = (await api.post(f"/api/v1/diagnoses/{diag['id']}/patches/manual", headers=AUTH["operator"],
                            json={"diff": FIX, "rationale": "reviewed fix"})).json()
    v = await api.post(f"/api/v1/patches/{patch['id']}/verifications", headers={**AUTH["operator"], "Idempotency-Key": f"vf-{uuid.uuid4().hex[:10]}"})
    vjob = await session.get(Job, uuid.UUID(v.json()["job_id"]))
    mark_attested(vjob)
    await RESULT_HOOKS["verify.run"](session, vjob, real_verified_result(vjob.payload), None)
    await session.commit()
    return inc, patch, repo, faulty


async def test_workflow_reaches_awaiting_approval_only_with_real_verification(api, session, lab_db, tmp_path, monkeypatch, settings) -> None:
    inc, patch, repo, faulty = await verified_patch(api, session, lab_db, tmp_path, monkeypatch, settings)
    detail = (await api.get(f"/api/v1/incidents/{inc['id']}", headers=AUTH["viewer"])).json()
    assert detail["workflow_status"] == "awaiting_approval"
    path = [t["to"] for t in detail["transitions"]]
    assert path == ["detected", "investigating", "reproduced", "patch_proposed", "verifying", "verified", "awaiting_approval"]
    v = (await session.execute(select(VerificationRun))).scalar_one()
    assert v.verified is True and v.result == "PASSED"


async def test_approval_rules(api, session, lab_db, tmp_path, monkeypatch, settings) -> None:
    inc, patch, repo, faulty = await verified_patch(api, session, lab_db, tmp_path, monkeypatch, settings)
    body = {"decision": "approved", "patch_digest": patch["diff_digest"], "patch_version": patch["version"], "comment": "lgtm"}
    assert (await api.post(f"/api/v1/patches/{patch['id']}/approvals", json=body,
                           headers={**AUTH["operator"], "Idempotency-Key": "ap-op-000001"})).status_code == 403
    wrong = await api.post(f"/api/v1/patches/{patch['id']}/approvals", json={**body, "patch_digest": "sha256:" + "0" * 64},
                           headers={**AUTH["approver"], "Idempotency-Key": "ap-wrong-0001"})
    assert wrong.status_code == 409 and wrong.json()["error"]["code"] == "patch_changed"
    ok_ = await api.post(f"/api/v1/patches/{patch['id']}/approvals", json=body,
                         headers={**AUTH["approver"], "Idempotency-Key": "ap-ok-000001"})
    assert ok_.status_code == 201 and ok_.json()["status"] == "active" and ok_.json()["baseline_sha"] == faulty
    again = await api.post(f"/api/v1/patches/{patch['id']}/approvals", json=body,
                           headers={**AUTH["admin"], "Idempotency-Key": "ap-dup-000001"})
    assert again.status_code == 409  # one decision per patch version


async def test_author_cannot_approve_own_patch(api, session, lab_db, tmp_path, monkeypatch, settings) -> None:
    inc, diag, *_ = await diagnosed(api, session, lab_db, tmp_path, monkeypatch, settings)
    patch = (await api.post(f"/api/v1/diagnoses/{diag['id']}/patches/manual", headers=AUTH["admin"],
                            json={"diff": FIX, "rationale": "self"})).json()
    await session.execute(update(PatchCandidate).values(status="proposed"))
    session.add(VerificationRun(patch_id=uuid.UUID(patch["id"]), status="completed", result="PASSED", execution_mode="real", verified=True))
    await session.commit()
    r = await api.post(f"/api/v1/patches/{patch['id']}/approvals", headers={**AUTH["admin"], "Idempotency-Key": "ap-self-00001"},
                       json={"decision": "approved", "patch_digest": patch["diff_digest"], "patch_version": patch["version"]})
    assert r.status_code == 403 and r.json()["error"]["code"] == "separation_of_duties"


async def test_simulated_verification_cannot_be_approved(api, session, lab_db, tmp_path, monkeypatch, settings) -> None:
    inc, diag, *_ = await diagnosed(api, session, lab_db, tmp_path, monkeypatch, settings)
    patch = (await api.post(f"/api/v1/diagnoses/{diag['id']}/patches/manual", headers=AUTH["operator"],
                            json={"diff": FIX, "rationale": "fix"})).json()
    await api.post(f"/api/v1/incidents/{inc['id']}/reproductions", json={}, headers={**AUTH["operator"], "Idempotency-Key": "rp-sim-appr1"})
    runner = agent("r-appr")
    await runner.run_once()
    await api.post(f"/api/v1/patches/{patch['id']}/verifications", headers={**AUTH["operator"], "Idempotency-Key": "vf-sim-appr1"})
    await runner.run_once()
    r = await api.post(f"/api/v1/patches/{patch['id']}/approvals", headers={**AUTH["approver"], "Idempotency-Key": "ap-sim-00001"},
                       json={"decision": "approved", "patch_digest": patch["diff_digest"], "patch_version": patch["version"]})
    assert r.status_code == 409 and r.json()["error"]["code"] == "verification_required"
    assert "PASSED/simulated" in r.json()["error"]["message"]


async def test_apply_to_lab_consumes_once_and_resolves_after_business_success(api, session, lab_db, tmp_path, monkeypatch, settings) -> None:
    inc, patch, repo, faulty = await verified_patch(api, session, lab_db, tmp_path, monkeypatch, settings)
    await api.post(f"/api/v1/patches/{patch['id']}/approvals", headers={**AUTH["approver"], "Idempotency-Key": "ap-apply-0001"},
                   json={"decision": "approved", "patch_digest": patch["diff_digest"], "patch_version": patch["version"]})
    r = await api.post(f"/api/v1/patches/{patch['id']}/apply-to-lab", headers={**AUTH["approver"], "Idempotency-Key": "apply-000001"})
    assert r.status_code == 202 and r.json()["scope"] == "lab only"
    second = await api.post(f"/api/v1/patches/{patch['id']}/apply-to-lab", headers={**AUTH["approver"], "Idempotency-Key": "apply-000002"})
    assert second.status_code == 409 and second.json()["error"]["code"] == "approval_required"
    lab = LabRepo(repo.path)
    assert lab.head() == faulty  # the request records the intent only; git is a worker step (ADR-0013)
    await drain()
    assert lab.head() != faulty and 'row["tracking_status"]' in (repo.path / "src/support_target/order_api/repository.py").read_text()
    job = await _runner_job(session, r.json()["apply_id"])
    assert job.kind == "lab.apply_patch" and job.payload["applied_commit"] == lab.head()
    # The acceptance bar is the approved verification's tests and failing request (ADR-0014).
    vjob = (await session.execute(select(Job).where(Job.kind == "verify.run"))).scalar_one()
    assert job.payload["acceptance"]["tests"] == vjob.payload["tests"]
    assert job.payload["acceptance"]["manifest"] == vjob.payload["manifest"]
    mark_attested(job)
    await RESULT_HOOKS["lab.apply_patch"](session, job, accepted_result(job), None)
    await session.commit()
    p = await session.get(PatchCandidate, uuid.UUID(patch["id"]))
    await session.refresh(p)
    assert p.status == "applied_to_lab"
    row = await session.get(LabApply, uuid.UUID(r.json()["apply_id"]))
    await session.refresh(row)
    assert [h["to"] for h in row.history][-3:] == ["deployed", "health_verified", "business_recovered"]
    assert row.status == "business_recovered" and row.acceptance["attested"] is True
    approval = (await session.execute(select(Approval))).scalar_one()
    assert approval.status == "consumed" and approval.consumed_by_job == job.id
    # Business success: the fixed order API serves the request again (fresh success span resolves alerts).
    from ghosttrace.db.models import Alert, Event
    from ghosttrace.incidents.detection import process_recoveries, sweep_incident_recovery
    span = (await session.execute(select(Event).where(Event.type == "span.ended", Event.service == "order-api"))).scalars().first()
    success = Event(event_id="manual-success-1", tenant_id=span.tenant_id, project_id=span.project_id, resource_id=span.resource_id,
                    resource_ref=span.resource_ref, type="span.ended", occurred_at=datetime.now(UTC), observed_at=datetime.now(UTC),
                    payload={"span_kind": "server", "http_status": 200, "url_path": "/orders/1001"}, source="otel:order-api",
                    provenance="observed", trace_id="f" * 32, service="order-api")
    session.add(success)
    await session.flush()
    await process_recoveries(session, [success])
    # The route success closes the route's own R10 alert only. The incident also holds the agent's and the MCP
    # server's get_order alerts (same trace); they are not closed by another operation's success (GT-F002 run 3,
    # ADR-0017 amendment) and keep the incident open.
    from ghosttrace.incidents.detection import failed_operation
    states = {await failed_operation(session, a): a.state for a in (await session.execute(select(Alert))).scalars()}
    assert states[("order-api", "route", "/orders/1001")] == "resolved"
    assert states[("order-mcp", "tool", "get_order")] == "firing" and states[("support-agent", "tool", "get_order")] == "firing"
    assert await sweep_incident_recovery(session, now=datetime.now(UTC) + timedelta(seconds=120)) == []
    # The agent's get_order call succeeds through the MCP server, in one trace (tool success + linked server span).
    common = {"tenant_id": span.tenant_id, "project_id": span.project_id, "resource_id": span.resource_id,
              "observed_at": datetime.now(UTC), "provenance": "observed", "trace_id": "e" * 32}
    tool_ok = [Event(event_id="manual-mcp-get-order", type="span.ended", occurred_at=datetime.now(UTC), service="order-mcp",
                     source="otel:order-mcp", payload={"span_kind": "server", "http_status": 200, "tool_name": "get_order"},
                     **common),
               Event(event_id="manual-agent-get-order", type="tool.succeeded", occurred_at=datetime.now(UTC),
                     service="support-agent", source="agent:support-agent", payload={"tool_name": "get_order"}, **common)]
    session.add_all(tool_ok)
    await session.flush()
    await process_recoveries(session, tool_ok)
    assert all(a.state == "resolved" for a in (await session.execute(select(Alert))).scalars())
    await sweep_incident_recovery(session, now=datetime.now(UTC) + timedelta(seconds=120))
    await session.commit()
    detail = (await api.get(f"/api/v1/incidents/{inc['id']}", headers=AUTH["viewer"])).json()
    assert detail["state"] == "resolved" and detail["workflow_status"] == "resolved"
    assert detail["resolved_at"] is not None  # the incident state time the strict lab check compares (driver strict-check)
    # spec console-approval-clarity, requirement 3: the timeline shows the approval and every apply step,
    # each item backed by an audit_events row.
    from ghosttrace.db.models import AuditEvent
    timeline = (await api.get(f"/api/v1/incidents/{inc['id']}/timeline", headers=AUTH["viewer"])).json()
    audited = [i for i in timeline if i["kind"] in ("approval", "lab_apply")]
    assert audited and all(i["ref"].startswith("audit:") for i in audited)
    seqs = {int(i["ref"].split(":")[1]) for i in audited}
    rows = {a.seq: a for a in (await session.execute(select(AuditEvent).where(AuditEvent.seq.in_(seqs)))).scalars()}
    assert set(rows) == seqs and all(rows[int(i["ref"][6:])].action == i["detail"]["action"] for i in audited)
    actions = [i["detail"]["action"] for i in audited]
    assert "approval.approved" in actions and "patch.apply_requested" in actions
    approved = next(i for i in audited if i["detail"]["action"] == "approval.approved")
    assert approved["source"] == "approver" and approved["detail"]["patch_digest"] == patch["diff_digest"]
    reached = [i["detail"]["decision"] for i in audited if i["kind"] == "lab_apply" and i["detail"]["action"].startswith("lab_apply")]
    assert reached[-3:] == ["deployed", "health_verified", "business_recovered"], reached
    # Requirement 7: every GhostTrace lifecycle item is an audit row and shows the state recorded then.
    lifecycle = [i for i in timeline if i["kind"] in ("transition", "diagnosis", "reproduction", "patch", "verification")]
    assert lifecycle and all(i["ref"].startswith("audit:") for i in lifecycle)
    assert "Patch v1 proposed" in [i["title"] for i in timeline if i["kind"] == "patch"]
    assert not any("applied_to_lab" in i["title"] for i in timeline if i["detail"].get("action") == "patch.created")
    assert {"none → detected", "awaiting_approval → resolved"} <= {i["title"] for i in lifecycle}
    alerts = [i for i in timeline if i["kind"] == "alert"]
    fired = [i for i in alerts if i["title"].endswith(" fired")]
    resolved = [i for i in alerts if " resolved" in i["title"]]
    assert fired and resolved and all("(resolved)" not in i["title"] for i in alerts)
    assert min(i["at"] for i in fired) < min(i["at"] for i in resolved)


async def test_incident_resolves_when_recovery_passed_before_the_apply_reported(api, session, lab_db, tmp_path,
                                                                               monkeypatch, settings) -> None:
    """Seen on the first real run: the acceptance replays' success spans pass the recovery gate (state
    resolved) before the runner reports the apply, so the open-incident sweep never saw the applied patch."""

    from ghosttrace.incidents.detection import sweep_incident_recovery

    inc, patch, repo, faulty = await verified_patch(api, session, lab_db, tmp_path, monkeypatch, settings)
    await _approve(api, patch, "ap-late-000001")
    r = await api.post(f"/api/v1/patches/{patch['id']}/apply-to-lab", headers={**AUTH["approver"], "Idempotency-Key": "apply-late-01"})
    await drain()
    job = await _runner_job(session, r.json()["apply_id"])
    await session.execute(update(Incident).where(Incident.id == uuid.UUID(inc["id"])).values(state="resolved"))
    await session.commit()
    assert await sweep_incident_recovery(session) == []  # the patch is not applied yet: nothing to close
    await session.commit()
    mark_attested(job)
    await RESULT_HOOKS["lab.apply_patch"](session, job, accepted_result(job), None)
    await session.commit()
    assert await sweep_incident_recovery(session) == [uuid.UUID(inc["id"])]
    await session.commit()
    detail = (await api.get(f"/api/v1/incidents/{inc['id']}", headers=AUTH["viewer"])).json()
    assert detail["workflow_status"] == "resolved" and detail["transitions"][-1]["to"] == "resolved"


async def test_baseline_change_revokes_approval(api, session, lab_db, tmp_path, monkeypatch, settings) -> None:
    inc, patch, repo, faulty = await verified_patch(api, session, lab_db, tmp_path, monkeypatch, settings)
    await api.post(f"/api/v1/patches/{patch['id']}/approvals", headers={**AUTH["approver"], "Idempotency-Key": "ap-base-00001"},
                   json={"decision": "approved", "patch_digest": patch["diff_digest"], "patch_version": patch["version"]})
    (repo.path / "README.local").write_text("lab drift\n")
    import subprocess
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "add", "README.local"], cwd=repo.path, check=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "drift"], cwd=repo.path, check=True)
    r = await api.post(f"/api/v1/patches/{patch['id']}/apply-to-lab", headers={**AUTH["approver"], "Idempotency-Key": "apply-base-01"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "baseline_changed"
    approval = (await session.execute(select(Approval))).scalar_one()
    assert approval.status == "revoked"
    # R11 (run 7): without an approval the patch is not "approved_for_lab" any more.
    p = (await api.get(f"/api/v1/patches/{patch['id']}", headers=AUTH["viewer"])).json()
    assert p["status"] == "proposed" and p["baseline_state"]["current"] is False
    assert not (await session.execute(select(LabApply))).scalars().all()


def _drift(repo: LabRepo, message: str = "drift") -> str:
    import subprocess
    (repo.path / "README.local").write_text(f"{message}\n")
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run([*git, "add", "README.local"], cwd=repo.path, check=True)
    subprocess.run([*git, "commit", "-qm", message], cwd=repo.path, check=True)
    return repo.head()


async def test_approval_refused_once_the_lab_no_longer_runs_the_baseline(api, session, lab_db, tmp_path, monkeypatch,
                                                                         settings) -> None:
    """spec console-approval-clarity R11 (GT-F001 run 7): the TTL restore moved the lab HEAD; approving must fail."""
    inc, patch, repo, faulty = await verified_patch(api, session, lab_db, tmp_path, monkeypatch, settings)
    target = (await session.execute(select(Target))).scalar_one()
    session.add(LabExperiment(target_id=target.id, scenario_id="GT-F001", ttl_seconds=180, status="running",
                              deadline=datetime.now(UTC) + timedelta(minutes=3), execution_mode="real",
                              created_by="test-operator", inject_result={"faulty_commit": faulty}))
    await session.commit()
    live = (await api.get(f"/api/v1/patches/{patch['id']}", headers=AUTH["viewer"])).json()["baseline_state"]
    assert live["current"] is True and live["lab_head"] == faulty == live["baseline"]
    assert live["experiment"]["status"] == "running" and live["experiment"]["deadline"]

    restored_head = _drift(repo, "restore GT-F001")  # what the watchdog restore does to the lab history
    await session.execute(update(LabExperiment).values(status="restored", restore_reason="TTL expired"))
    await session.commit()
    listed = (await api.get(f"/api/v1/incidents/{inc['id']}/patches", headers=AUTH["viewer"])).json()
    state = listed[0]["baseline_state"]
    assert state["current"] is False and state["lab_head"] == restored_head
    assert state["experiment"]["status"] == "restored" and state["experiment"]["restore_reason"] == "TTL expired"

    r = await api.post(f"/api/v1/patches/{patch['id']}/approvals", headers={**AUTH["approver"], "Idempotency-Key": "ap-late-00001"},
                       json={"decision": "approved", "patch_digest": patch["diff_digest"], "patch_version": patch["version"]})
    assert r.status_code == 409 and r.json()["error"]["code"] == "baseline_changed", r.text
    assert "experiment restored" in r.json()["error"]["message"]
    assert not (await session.execute(select(Approval))).scalars().all()
    p = (await api.get(f"/api/v1/patches/{patch['id']}", headers=AUTH["viewer"])).json()
    assert p["status"] == "proposed"
    # Rejecting stays possible: it authorises nothing.
    rej = await api.post(f"/api/v1/patches/{patch['id']}/approvals", headers={**AUTH["approver"], "Idempotency-Key": "ap-late-00002"},
                         json={"decision": "rejected", "patch_digest": patch["diff_digest"], "patch_version": patch["version"]})
    assert rej.status_code == 201, rej.text


async def test_expiry_and_failed_apply_rollback(api, session, lab_db, tmp_path, monkeypatch, settings) -> None:
    from ghosttrace.approval.service import expire_approvals

    inc, patch, repo, faulty = await verified_patch(api, session, lab_db, tmp_path, monkeypatch, settings)
    await api.post(f"/api/v1/patches/{patch['id']}/approvals", headers={**AUTH["approver"], "Idempotency-Key": "ap-exp-000001"},
                   json={"decision": "approved", "patch_digest": patch["diff_digest"], "patch_version": patch["version"]})
    await session.execute(update(Approval).values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
    assert await expire_approvals(session) == 1
    await session.commit()
    p = await session.get(PatchCandidate, uuid.UUID(patch["id"]))
    await session.refresh(p)
    assert p.status == "proposed"
    p2 = (await api.get(f"/api/v1/patches/{patch['id']}", headers=AUTH["viewer"])).json()
    await api.post(f"/api/v1/patches/{patch['id']}/approvals", headers={**AUTH["approver"], "Idempotency-Key": "ap-exp-000002"},
                   json={"decision": "approved", "patch_digest": p2["diff_digest"], "patch_version": p2["version"]})
    r = await api.post(f"/api/v1/patches/{patch['id']}/apply-to-lab", headers={**AUTH["approver"], "Idempotency-Key": "apply-fail-01"})
    await drain()
    job = await _runner_job(session, r.json()["apply_id"])
    await RESULT_HOOKS["lab.apply_patch"](session, job, RunnerResult(execution_mode="real", status="failed",
                                                                     error={"code": "health_check_failed"}), None)
    await session.commit()
    await drain()  # the git rollback is a saga step
    await session.refresh(p)
    assert p.status == "failed" and p.risk["lab_apply"]["rollback_commit"]
    assert 'row["shipping_status"]' in (repo.path / "src/support_target/order_api/repository.py").read_text()


async def _approve(api, patch, key: str) -> dict:  # type: ignore[no-untyped-def,type-arg]
    r = await api.post(f"/api/v1/patches/{patch['id']}/approvals", headers={**AUTH["approver"], "Idempotency-Key": key},
                       json={"decision": "approved", "patch_digest": patch["diff_digest"], "patch_version": patch["version"]})
    assert r.status_code == 201, r.text
    return r.json()  # type: ignore[no-any-return]


async def _apply_jobs(session) -> list[Job]:  # type: ignore[no-untyped-def]
    return list((await session.execute(select(Job).where(Job.kind == "lab.apply_patch"))).scalars())


async def test_reject_after_approval_revokes_approval_and_blocks_apply(api, session, lab_db, tmp_path, monkeypatch, settings) -> None:
    """real verified → approved → operator rejects → the approval is dead and nothing reaches the lab."""

    inc, patch, repo, faulty = await verified_patch(api, session, lab_db, tmp_path, monkeypatch, settings)
    approval = await _approve(api, patch, "ap-rej-000001")
    current = (await api.get(f"/api/v1/patches/{patch['id']}", headers=AUTH["viewer"])).json()
    assert current["status"] == "approved_for_lab"

    # A stale rejection changes nothing: the approval stays active and the patch stays approved.
    stale = await api.post(f"/api/v1/patches/{patch['id']}/reject", headers=AUTH["operator"],
                           json={"reason": "stale view", "expected_version": current["row_version"] - 1})
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "version_conflict"
    listed = (await api.get(f"/api/v1/patches/{patch['id']}/approvals", headers=AUTH["viewer"])).json()
    assert [a["status"] for a in listed] == ["active"]

    r = await api.post(f"/api/v1/patches/{patch['id']}/reject", headers=AUTH["operator"],
                       json={"reason": "regression risk found in review", "expected_version": current["row_version"]})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "rejected" and r.json()["row_version"] == current["row_version"] + 1
    listed = (await api.get(f"/api/v1/patches/{patch['id']}/approvals", headers=AUTH["viewer"])).json()
    assert [(a["id"], a["status"], a["consumed_at"]) for a in listed] == [(approval["id"], "revoked", None)]
    detail = (await api.get(f"/api/v1/incidents/{inc['id']}", headers=AUTH["viewer"])).json()
    assert detail["workflow_status"] == "patch_proposed"
    assert [t["to"] for t in detail["transitions"]][-2:] == ["awaiting_approval", "patch_proposed"]

    applied = await api.post(f"/api/v1/patches/{patch['id']}/apply-to-lab",
                             headers={**AUTH["approver"], "Idempotency-Key": "apply-rej-0001"})
    assert applied.status_code == 409 and applied.json()["error"]["code"] == "invalid_patch_state"
    assert LabRepo(repo.path).head() == faulty
    assert 'row["shipping_status"]' in (repo.path / "src/support_target/order_api/repository.py").read_text()
    assert await _apply_jobs(session) == []
    a = await session.get(Approval, uuid.UUID(approval["id"]))
    await session.refresh(a)
    assert a.status == "revoked" and a.consumed_at is None and a.consumed_by_job is None

    from ghosttrace.db.models import AuditEvent
    trail = (await session.execute(select(AuditEvent.action, AuditEvent.entity_id, AuditEvent.details)
                                   .where(AuditEvent.entity_id.in_([patch["id"], approval["id"]]))
                                   .order_by(AuditEvent.seq))).all()
    actions = [row.action for row in trail]
    assert actions.index("approval.revoked") < actions.index("patch.rejected")
    assert "patch.apply_requested" not in actions
    rejected = next(row for row in trail if row.action == "patch.rejected")
    assert rejected.details["revoked_approvals"] == [approval["id"]]
    assert (await api.get("/api/v1/audit/integrity", headers=AUTH["admin"])).json()["ok"] is True


async def test_apply_refuses_patch_no_longer_approved_even_with_active_approval(api, session, lab_db, tmp_path, monkeypatch, settings) -> None:
    """apply-to-lab checks the patch itself, not only the approval (e.g. rows written before the fix)."""

    inc, patch, repo, faulty = await verified_patch(api, session, lab_db, tmp_path, monkeypatch, settings)
    approval = await _approve(api, patch, "ap-div-000001")
    await session.execute(update(PatchCandidate).where(PatchCandidate.id == uuid.UUID(patch["id"])).values(status="rejected"))
    await session.commit()
    r = await api.post(f"/api/v1/patches/{patch['id']}/apply-to-lab",
                       headers={**AUTH["approver"], "Idempotency-Key": "apply-div-0001"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "invalid_patch_state"
    a = await session.get(Approval, uuid.UUID(approval["id"]))
    await session.refresh(a)
    assert a.status == "active" and a.consumed_at is None  # not consumed by a refused apply
    assert LabRepo(repo.path).head() == faulty and await _apply_jobs(session) == []


async def test_reject_refused_once_apply_was_dispatched(api, session, lab_db, tmp_path, monkeypatch, settings) -> None:
    inc, patch, repo, faulty = await verified_patch(api, session, lab_db, tmp_path, monkeypatch, settings)
    approval = await _approve(api, patch, "ap-dsp-000001")
    applied = await api.post(f"/api/v1/patches/{patch['id']}/apply-to-lab",
                             headers={**AUTH["approver"], "Idempotency-Key": "apply-dsp-0001"})
    assert applied.status_code == 202
    current = (await api.get(f"/api/v1/patches/{patch['id']}", headers=AUTH["viewer"])).json()
    r = await api.post(f"/api/v1/patches/{patch['id']}/reject", headers=AUTH["operator"],
                       json={"reason": "too late", "expected_version": current["row_version"]})
    assert r.status_code == 409 and r.json()["error"]["code"] == "apply_dispatched"
    after = (await api.get(f"/api/v1/patches/{patch['id']}", headers=AUTH["viewer"])).json()
    assert after["status"] == "approved_for_lab" and after["row_version"] == current["row_version"]
    listed = (await api.get(f"/api/v1/patches/{patch['id']}/approvals", headers=AUTH["viewer"])).json()
    assert [(a["id"], a["status"]) for a in listed] == [(approval["id"], "consumed")]


async def test_fault_lab_experiments(api, session, settings) -> None:
    r = await api.post("/api/v1/lab/experiments", json={"scenario_id": "GT-F001"},
                       headers={**AUTH["operator"], "Idempotency-Key": "lab-f001-0001"})
    assert r.status_code == 202, r.text
    exp = (await api.get(f"/api/v1/lab/experiments/{r.json()['resource_id']}", headers=AUTH["viewer"])).json()
    # ADR-0016: the request records the intent only; git is untouched until the worker step.
    assert exp["status"] == "requested" and exp["ttl_seconds"] == 1800 and exp["inject_result"] == {}
    assert r.json()["job_id"] == exp["step_job_id"]
    repo = LabRepo(settings.lab_repo_path)
    source = repo.path / "src/support_target/order_api/repository.py"
    assert 'row["tracking_status"]' in source.read_text()
    busy = await api.post("/api/v1/lab/experiments", json={"scenario_id": "GT-F003"},
                          headers={**AUTH["operator"], "Idempotency-Key": "lab-f003-0001"})
    assert busy.status_code == 409 and busy.json()["error"]["code"] == "experiment_running"
    await drain()
    exp = (await api.get(f"/api/v1/lab/experiments/{exp['id']}", headers=AUTH["viewer"])).json()
    assert exp["status"] == "preparing" and exp["inject_result"]["faulty_commit"] == repo.head()
    assert 'row["shipping_status"]' in source.read_text()
    assert [h["to"] for h in exp["history"]] == ["requested", "fault_committed", "preparing"]
    runner = agent("r-lab")
    await runner.run_once()
    exp = (await api.get(f"/api/v1/lab/experiments/{exp['id']}", headers=AUTH["viewer"])).json()
    assert exp["status"] == "running" and exp["execution_mode"] == "simulated"
    restored = (await api.post(f"/api/v1/lab/experiments/{exp['id']}/restore", headers=AUTH["operator"])).json()
    assert restored["status"] == "restore_requested"
    assert 'row["shipping_status"]' in source.read_text()  # the request did not touch git
    await drain()
    exp = (await api.get(f"/api/v1/lab/experiments/{exp['id']}", headers=AUTH["viewer"])).json()
    assert exp["status"] == "restoring" and exp["restore_commit"] == repo.head()
    assert 'row["tracking_status"]' in source.read_text()
    await runner.run_once()
    exp = (await api.get(f"/api/v1/lab/experiments/{exp['id']}", headers=AUTH["viewer"])).json()
    assert exp["status"] == "restored"
    # TTL caps and watchdog
    f003 = await api.post("/api/v1/lab/experiments", json={"scenario_id": "GT-F003", "ttl_seconds": 3600},
                          headers={**AUTH["operator"], "Idempotency-Key": "lab-f003-0002"})
    e3 = await session.get(LabExperiment, uuid.UUID(f003.json()["resource_id"]))
    assert e3.ttl_seconds == 180
    await session.execute(update(LabExperiment).where(LabExperiment.id == e3.id).values(deadline=datetime.now(UTC) - timedelta(seconds=1)))
    assert await enforce_deadlines(session) == 1
    await session.commit()
    await session.refresh(e3)
    assert e3.status == "restore_requested"
    loop = await api.post("/api/v1/lab/experiments", json={"scenario_id": "GT-F006"},
                          headers={**AUTH["operator"], "Idempotency-Key": "lab-f006-0001"})
    assert loop.status_code == 409 and loop.json()["error"]["code"] in ("requires_real_model", "experiment_running")
    scen = {s["id"]: s for s in (await api.get("/api/v1/lab/scenarios", headers=AUTH["viewer"])).json()}
    assert scen["GT-F006"]["ready"] is False and "real model" in scen["GT-F006"]["blockers"][-1]
    _ = Incident
