# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""GT-F001 diagnosis: real lab fault (patched lab repository) → telemetry → 202 job →
vendored LayerTrace revision + R10 → authorized code location."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from ghosttrace.db.models import Diagnosis, Incident, Target
from ghosttrace.lab.repository import init_lab_repo
from ghosttrace.worker.main import drain
from tests.conftest import AUTH
from tests.integration.test_incident_detection import push
from tests.support.target_harness import (
    FAULT_PATCH_F001,
    TARGET_SOURCE,
    load_lab_function,
    target_harness,
    tool_then_answer,
)

pytestmark = [pytest.mark.pg, pytest.mark.integration]


@pytest.fixture(scope="session")
def lab_db(pg_server) -> str:  # type: ignore[no-untyped-def]
    return pg_server.create_database("gt_diag_lab")


async def gt_f001_incident(api, session, lab_db, tmp_path, monkeypatch, settings):  # type: ignore[no-untyped-def]
    from support_target.order_api import repository

    repo = init_lab_repo(TARGET_SOURCE, settings.lab_repo_path)
    baseline = repo.head()
    faulty_sha = repo.commit_patch(FAULT_PATCH_F001.read_text(), "lab fault GT-F001")
    faulty = load_lab_function(repo.path, "src/support_target/order_api/repository.py", "build_order_view")
    async with target_harness(lab_db, tmp_path) as target:
        monkeypatch.setattr(repository, "build_order_view", faulty)
        reply = await target.chat(tool_then_answer("get_order", {"order_id": 1001}), "where is order 1001?")
        await push(api, target)
    # Point the target registration at the lab repository (authorized code location).
    t = (await session.execute(select(Target))).scalar_one()
    t.code_ref = str(repo.path)
    await session.commit()
    inc = (await api.get("/api/v1/incidents", headers=AUTH["viewer"])).json()["items"][0]
    return inc, reply, repo, baseline, faulty_sha


async def test_gt_f001_rules_diagnosis_locates_code(api, session, lab_db, tmp_path, monkeypatch, settings) -> None:
    inc, reply, repo, baseline, faulty_sha = await gt_f001_incident(api, session, lab_db, tmp_path, monkeypatch, settings)
    headers = {**AUTH["operator"], "Idempotency-Key": "diag-req-0001"}
    r = await api.post(f"/api/v1/incidents/{inc['id']}/diagnoses", json={"use_llm": False}, headers=headers)
    assert r.status_code == 202
    again = await api.post(f"/api/v1/incidents/{inc['id']}/diagnoses", json={"use_llm": False}, headers=headers)
    assert again.json()["job_id"] == r.json()["job_id"]
    reused = await api.post(f"/api/v1/incidents/{inc['id']}/diagnoses", json={"use_llm": True}, headers=headers)
    assert reused.status_code == 409
    job = (await api.get(f"/api/v1/jobs/{r.json()['job_id']}", headers=AUTH["viewer"])).json()
    assert job["status"] == "queued"
    ran = await drain()
    assert ran and ran[0]["status"] == "succeeded", ran
    job = (await api.get(f"/api/v1/jobs/{r.json()['job_id']}", headers=AUTH["viewer"])).json()
    diagnosis = (await api.get(f"/api/v1/diagnoses/{job['result']['diagnosis_id']}", headers=AUTH["viewer"])).json()
    c0 = diagnosis["candidates"][0]
    assert diagnosis["assessment"] == "supported", (c0["support_level"], c0["missing"], c0["contradicting"])
    assert diagnosis["category"] == "application.code_exception" and diagnosis["generated_by"] == "rules_only"
    top = diagnosis["hypotheses"][0]
    assert top["rule_id"] == "R10" and top["recommended_next_action"] == "reproduce_in_lab"
    loc = top["code_location"]
    assert loc["file"] == "src/support_target/order_api/repository.py" and loc["authorized"] is True
    assert loc["function"] == "build_order_view"
    faulty_line = repo.show(faulty_sha, loc["file"]).splitlines()[loc["line"] - 1]
    assert 'row["shipping_status"]' in faulty_line  # the cited line is the faulty one
    assert set(top["supporting_evidence_ids"]) <= {str(i) for i in diagnosis["supporting_evidence_ids"]}
    assert diagnosis["rule_versions"]["R10"] == "1.0.0" and diagnosis["rule_versions"]["R0"]
    evidence = (await api.get(f"/api/v1/incidents/{inc['id']}/evidence", headers=AUTH["viewer"])).json()
    claims = [e["claim"] for e in evidence["supporting"]]
    assert any("KeyError raised in build_order_view" in c for c in claims)
    assert all(e["source_type"] == "live_execution" for e in evidence["supporting"])
    detail = (await api.get(f"/api/v1/incidents/{inc['id']}", headers=AUTH["viewer"])).json()
    assert detail["workflow_status"] == "investigating"


async def test_no_new_revision_without_new_evidence(api, session, lab_db, tmp_path, monkeypatch, settings) -> None:
    inc, *_ = await gt_f001_incident(api, session, lab_db, tmp_path, monkeypatch, settings)
    for key in ("diag-a-000001", "diag-b-000002"):
        await api.post(f"/api/v1/incidents/{inc['id']}/diagnoses", json={"use_llm": False},
                       headers={**AUTH["operator"], "Idempotency-Key": key})
    results = await drain()
    assert [r["status"] for r in results] == ["succeeded", "succeeded"]
    revisions = (await api.get(f"/api/v1/incidents/{inc['id']}/diagnoses", headers=AUTH["viewer"])).json()
    assert [d["revision"] for d in revisions] == [1]


async def test_insufficient_evidence_does_not_guess(api, session, settings) -> None:
    """An incident whose only alert has no exception evidence must not get a supported root cause."""
    import uuid
    from datetime import UTC, datetime

    from ghosttrace.db.models import Alert, Resource
    from ghosttrace.projects import ensure_default_project, ensure_default_target

    project = await ensure_default_project(session)
    target = await ensure_default_target(session)
    now = datetime.now(UTC)
    res = Resource(tenant_id=uuid.UUID(settings.tenant_id), project_id=project.uuid, kind="service_instance",
                   provider="otel", provider_instance=project.id, source_id="mystery@x", provenance="observed",
                   first_seen=now, last_seen=now)
    session.add(res)
    await session.flush()
    incident = Incident(tenant_id=res.tenant_id, project_id=project.uuid, fingerprint="fp-mystery", severity="P3",
                        first_seen=now, last_seen=now, target_id=target.id, title="mystery")
    session.add(incident)
    await session.flush()
    session.add(Alert(tenant_id=res.tenant_id, project_id=project.uuid, rule_id="R10", rule_version="1.0.0",
                      fingerprint="fp-mystery", resource_id=res.id, state="firing", severity="error",
                      starts_at=now, source="manual", provenance="manual"))
    await session.commit()
    await api.post(f"/api/v1/incidents/{incident.id}/diagnoses", json={"use_llm": False},
                   headers={**AUTH["operator"], "Idempotency-Key": "diag-mystery-01"})
    await drain()
    d = (await session.execute(select(Diagnosis).where(Diagnosis.incident_id == incident.id))).scalar_one()
    assert d.assessment == "insufficient_evidence" and d.hypotheses == []
    assert any("insufficient" in m or "证据不足" in m for m in d.missing_evidence)
    await session.refresh(incident)
    assert incident.workflow_status == "insufficient_evidence"
