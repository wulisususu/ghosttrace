# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Remote runner protocol end to end with the simulated executor (FakeRunner).

These prove the protocol, authentication, leases and state handling. They do
NOT prove real sandbox execution: every result is execution_mode=simulated and
the verification is never marked verified.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import update

from ghosttrace.api.app import create_app
from ghosttrace.db.models import Artifact, Job, Reproduction, VerificationRun
from ghosttrace.runner.agent import RunnerAgent, RunnerConfig
from ghosttrace.runner.executors.fake import FakeLabExecutor
from tests.conftest import AUTH
from tests.integration.test_repro_and_patch import FIX, diagnosed

pytestmark = [pytest.mark.pg, pytest.mark.integration]
SECRET = "test-runner-registration-secret-0123"
CAPS = ["simulated", "repro.run", "verify.run", "lab.inject_fault", "lab.restore_fault", "lab.apply_patch", "lab.health_check"]


@pytest.fixture(scope="session")
def lab_db(pg_server) -> str:  # type: ignore[no-untyped-def]
    return pg_server.create_database("gt_runner_lab")


def agent(name: str = "lab-runner-sim", executor=None, caps=CAPS) -> RunnerAgent:  # type: ignore[no-untyped-def]
    app = create_app()
    return RunnerAgent(RunnerConfig(api_base="http://gt.test", name=name, capabilities=caps, registration_secret=SECRET),
                       executor or FakeLabExecutor(), transport=httpx.ASGITransport(app=app))


async def test_registration_and_credential_scopes(api) -> None:
    bad = await api.post("/api/v1/runners/register", json={"registration_secret": "x" * 20, "name": "r-bad",
                                                           "capabilities": ["simulated"], "executor_kind": "simulated", "version": "1"})
    assert bad.status_code == 401
    a = agent("r-scope")
    data = await a.register()
    cred = {"Authorization": f"Bearer {data['credential']}"}
    assert (await api.get("/api/v1/incidents", headers=cred)).status_code == 403  # runner cannot use user API
    assert (await api.post("/api/v1/runner/jobs/claim", json={}, headers=AUTH["admin"])).status_code == 403
    assert (await api.post("/api/v1/runner/jobs/claim", json={}, headers=cred)).status_code == 204
    runners = (await api.get("/api/v1/runners", headers=AUTH["viewer"])).json()
    assert runners[0]["executor_kind"] == "simulated" and runners[0]["status"] == "online"
    await api.post(f"/api/v1/runners/{data['runner_id']}/revoke", headers=AUTH["admin"])
    assert (await api.post("/api/v1/runner/jobs/claim", json={}, headers=cred)).status_code == 401


async def test_simulated_end_to_end_never_verified(api, session, lab_db, tmp_path, monkeypatch, settings) -> None:
    inc, diag, repo, baseline, faulty = await diagnosed(api, session, lab_db, tmp_path, monkeypatch, settings)
    r = await api.post(f"/api/v1/incidents/{inc['id']}/reproductions", json={},
                       headers={**AUTH["operator"], "Idempotency-Key": "rp-sim-000001"})
    runner = agent()
    out = await runner.run_once()
    assert out and out["status"] == "succeeded"
    repro = (await api.get(f"/api/v1/reproductions/{r.json()['resource_id']}", headers=AUTH["viewer"])).json()
    assert repro["result"] == "reproduced" and repro["execution_mode"] == "simulated" and len(repro["runs"]) == 3
    assert (await session.get(Job, uuid.UUID(r.json()["job_id"]))) is not None
    artifacts = (await session.execute(Artifact.__table__.select())).all()
    assert artifacts and artifacts[0].sha256
    patch = (await api.post(f"/api/v1/diagnoses/{diag['id']}/patches/manual", headers=AUTH["operator"],
                            json={"diff": FIX, "rationale": "reviewed fix"})).json()
    v = await api.post(f"/api/v1/patches/{patch['id']}/verifications", headers={**AUTH["operator"], "Idempotency-Key": "vf-sim-00001"})
    assert v.status_code == 202, v.text
    assert (await runner.run_once())["status"] == "succeeded"
    ver = (await api.get(f"/api/v1/verifications/{v.json()['resource_id']}", headers=AUTH["viewer"])).json()
    assert ver["result"] == "PASSED" and ver["execution_mode"] == "simulated" and ver["verified"] is False
    assert "simulated" in ver["reasons"][0]
    detail = (await api.get(f"/api/v1/incidents/{inc['id']}", headers=AUTH["viewer"])).json()
    assert detail["workflow_status"] == "investigating"  # nothing real happened


async def test_simulated_runner_cannot_claim_real_execution(api, session, lab_db, tmp_path, monkeypatch, settings) -> None:
    inc, diag, *_ = await diagnosed(api, session, lab_db, tmp_path, monkeypatch, settings)
    await api.post(f"/api/v1/incidents/{inc['id']}/reproductions", json={}, headers={**AUTH["operator"], "Idempotency-Key": "rp-cheat-0001"})
    a = agent("r-cheat")
    await a.register()
    job = await a.claim()
    r = await api.post(f"/api/v1/runner/jobs/{job.job_id}/complete", headers={"Authorization": f"Bearer {a.credential}"},
                       json={"lease_token": job.lease_token, "result": {"execution_mode": "real", "status": "succeeded"}})
    assert r.status_code == 422 and r.json()["error"]["code"] == "execution_mode_mismatch"


async def test_cancellation_and_lease_loss(api, session, lab_db, tmp_path, monkeypatch, settings) -> None:
    inc, diag, *_ = await diagnosed(api, session, lab_db, tmp_path, monkeypatch, settings)
    r = await api.post(f"/api/v1/incidents/{inc['id']}/reproductions", json={}, headers={**AUTH["operator"], "Idempotency-Key": "rp-cancel-001"})
    a = agent("r-cancel")
    await a.register()
    job = await a.claim()
    await api.post(f"/api/v1/jobs/{job.job_id}/cancel", headers=AUTH["operator"])
    assert await a._job_heartbeat(job) is True
    done = await api.post(f"/api/v1/runner/jobs/{job.job_id}/cancelled", headers={"Authorization": f"Bearer {a.credential}"},
                          json={"lease_token": job.lease_token})
    assert done.json()["status"] == "cancelled"
    repro = await session.get(Reproduction, uuid.UUID(r.json()["resource_id"]))
    await session.refresh(repro)
    assert repro.result == "blocked"
    # Lease loss: a second job whose lease expires is reassigned; the first holder is refused.
    r2 = await api.post(f"/api/v1/incidents/{inc['id']}/reproductions", json={}, headers={**AUTH["operator"], "Idempotency-Key": "rp-lease-0001"})
    first = agent("r-lease-1")
    await first.register()
    j1 = await first.claim()
    await session.execute(update(Job).where(Job.id == uuid.UUID(j1.job_id)).values(lease_expires_at=datetime.now(UTC) - timedelta(seconds=1)))
    await session.commit()
    second = agent("r-lease-2")
    await second.register()
    j2 = await second.claim()
    assert j2.job_id == j1.job_id and j2.attempt == 2
    stale = await api.post(f"/api/v1/runner/jobs/{j1.job_id}/complete", headers={"Authorization": f"Bearer {first.credential}"},
                           json={"lease_token": j1.lease_token, "result": {"execution_mode": "simulated", "status": "succeeded"}})
    assert stale.status_code == 404  # not leased to this runner any more
    assert r2.status_code == 202


async def test_capabilities_concurrency_and_bundle(api, session, lab_db, tmp_path, monkeypatch, settings) -> None:
    inc, diag, repo, baseline, faulty = await diagnosed(api, session, lab_db, tmp_path, monkeypatch, settings)
    await api.post(f"/api/v1/incidents/{inc['id']}/reproductions", json={}, headers={**AUTH["operator"], "Idempotency-Key": "rp-caps-00001"})
    await api.post(f"/api/v1/incidents/{inc['id']}/reproductions", json={}, headers={**AUTH["operator"], "Idempotency-Key": "rp-caps-00002"})
    verify_only = agent("r-verify-only", caps=["simulated", "verify.run"])
    await verify_only.register()
    assert await verify_only.claim() is None
    worker = agent("r-one")
    await worker.register()
    j = await worker.claim()
    assert j is not None and await worker.claim() is None  # max_concurrency=1
    bundle = await worker.fetch_bundle(j.target_id, faulty)
    assert bundle.startswith(b"# v2 git bundle") or bundle.startswith(b"# v3 git bundle")
    cred = {"Authorization": f"Bearer {worker.credential}"}
    assert (await api.get("/api/v1/runner/lab-repo/bundle", params={"sha": "abc", "target_id": j.target_id}, headers=cred)).status_code == 422
    assert (await api.get("/api/v1/runner/lab-repo/bundle", params={"sha": "0" * 40, "target_id": j.target_id}, headers=cred)).status_code == 404


async def test_artifact_upload_is_redacted_and_typed(api, session, lab_db, tmp_path, monkeypatch, settings) -> None:
    inc, diag, *_ = await diagnosed(api, session, lab_db, tmp_path, monkeypatch, settings)
    await api.post(f"/api/v1/incidents/{inc['id']}/reproductions", json={}, headers={**AUTH["operator"], "Idempotency-Key": "rp-art-000001"})
    a = agent("r-art")
    await a.register()
    j = await a.claim()
    out = await a.upload_artifact(j, "log", "run.txt", b"Authorization: Bearer fake-token-abcdefghijklmnopqrstuvwxyz0123456789\nok")
    assert out["redacted"] is True
    cred = {"Authorization": f"Bearer {a.credential}"}
    bad = await api.post(f"/api/v1/runner/jobs/{j.job_id}/artifacts", headers=cred,
                         data={"lease_token": j.lease_token, "kind": "bin"}, files={"file": ("x.bin", b"\x00\x01", "application/octet-stream")})
    assert bad.status_code == 415
    _ = VerificationRun


async def test_restarted_runner_reclaims_its_own_expired_job(api, session, lab_db, tmp_path, monkeypatch, settings) -> None:
    """Found on the lab host (RL-15): a runner restarted mid-job left the job "running" with an expired lease;
    the concurrency check counted it, so the restarted runner (max_concurrency=1) never claimed again."""
    inc, diag, *_ = await diagnosed(api, session, lab_db, tmp_path, monkeypatch, settings)
    await api.post(f"/api/v1/incidents/{inc['id']}/reproductions", json={},
                   headers={**AUTH["operator"], "Idempotency-Key": "rp-restart-01"})
    before = agent("r-restart")
    await before.register()
    j1 = await before.claim()
    assert j1 is not None
    await session.execute(update(Job).where(Job.id == uuid.UUID(j1.job_id))
                          .values(lease_expires_at=datetime.now(UTC) - timedelta(seconds=1)))
    await session.commit()
    after = agent("r-restart")  # same name: the restarted process
    await after.register()
    j2 = await after.claim()
    assert j2 is not None and j2.job_id == j1.job_id and j2.attempt == 2 and j2.lease_token != j1.lease_token
