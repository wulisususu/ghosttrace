# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""P0 spec transaction-commit-before-response: critical writes commit before the response is sent.

``get_session`` is a request-scoped yield dependency; FastAPI 0.162 runs its ``commit()`` after the response
has been sent. The in-process ``ASGITransport`` waits for the whole ASGI call, so the existing suite could
not see it. These tests run a real uvicorn server and stretch every commit by ``DELAY`` seconds: before the
fix the response is sent first, so an immediate read sees the old data; after the fix the response waits.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import pytest_asyncio
from fastapi.routing import APIRoute
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ghosttrace.api.app import create_app
from ghosttrace.audit import chain
from ghosttrace.db.models import (
    AuditEvent,
    IdempotencyRecord,
    Incident,
    IncidentTransition,
    Job,
    LabExperiment,
)
from ghosttrace.db.session import get_session
from ghosttrace.projects import ensure_default_project
from tests.conftest import AUTH
from tests.integration.test_approval_and_lab import verified_patch

pytestmark = [pytest.mark.pg, pytest.mark.integration]

DELAY = 0.5

# Critical writes (requirements.md, "关键写接口"): the session must be function-scoped.
CRITICAL = {
    ("POST", "/api/v1/incidents/{incident_id}/transitions"),
    ("POST", "/api/v1/incidents/{incident_id}/acknowledge"),
    ("POST", "/api/v1/incidents/{incident_id}/security-review"),
    ("POST", "/api/v1/incidents/{incident_id}/severity"),
    ("POST", "/api/v1/patches/{patch_id}/approvals"),
    ("POST", "/api/v1/approvals/{approval_id}/cancel"),
    ("POST", "/api/v1/patches/{patch_id}/reject"),
    ("POST", "/api/v1/diagnoses/{diagnosis_id}/patches/manual"),
    ("POST", "/api/v1/patches/{patch_id}/apply-to-lab"),
    ("POST", "/api/v1/lab-applies/{apply_id}/reconcile"),
    ("POST", "/api/v1/lab/experiments"),
    ("POST", "/api/v1/lab/experiments/{experiment_id}/restore"),
    ("POST", "/api/v1/incidents/{incident_id}/diagnoses"),
    ("POST", "/api/v1/incidents/{incident_id}/reproductions"),
    ("POST", "/api/v1/diagnoses/{diagnosis_id}/patches"),
    ("POST", "/api/v1/patches/{patch_id}/verifications"),
    ("POST", "/api/v1/jobs/{job_id}/cancel"),
    ("POST", "/api/v1/runner/jobs/claim"),
    ("POST", "/api/v1/runner/jobs/{job_id}/heartbeat"),
    ("POST", "/api/v1/runner/jobs/{job_id}/complete"),
    ("POST", "/api/v1/runner/jobs/{job_id}/fail"),
    ("POST", "/api/v1/runner/jobs/{job_id}/cancelled"),
    ("POST", "/api/v1/runner/jobs/{job_id}/artifacts"),
    ("POST", "/api/v1/reconciliation/incidents:apply"),
    ("POST", "/api/v1/integrations/layertrace/sync"),
    # Second round (requirements.md, "第二轮分类"): a shipped client relies on these writes after the 2xx.
    ("POST", "/api/v1/otlp/v1/traces"), ("POST", "/api/v1/events:batch"), ("POST", "/api/v1/telemetry/events"),
    ("POST", "/api/v1/probes/{probe_id}/events"),
    ("POST", "/api/v1/probes/{probe_id}:inventory"), ("POST", "/api/v1/probes/{probe_id}/inventory"),
    ("POST", "/api/v1/probes:register"), ("POST", "/api/v1/probes/register"),
    ("POST", "/api/v1/probes/{probe_id}:revoke"), ("POST", "/api/v1/probes/{probe_id}/revoke"),
    ("POST", "/api/v1/runners/enroll-challenge"), ("POST", "/api/v1/runners/register"),
    ("POST", "/api/v1/runners/{runner_id}/revoke"),
    ("POST", "/api/v1/identities:reassociate"),
}
# Audited twice and deliberately left request-scoped: no shipped client depends on the write right after the 2xx,
# or the routes do not touch the database (requirements.md, "第二轮分类").
AUDITED_DEFERRED = {
    ("POST", "/api/v1/session"), ("DELETE", "/api/v1/session"), ("POST", "/api/v1/security/scan"),
    ("POST", "/api/v1/security/decide"),
    ("POST", "/api/v1/probes/{probe_id}:heartbeat"), ("POST", "/api/v1/probes/{probe_id}/heartbeat"),
    ("POST", "/api/v1/runners"), ("POST", "/api/v1/runner/heartbeat"),
    ("POST", "/api/v1/targets"),
}


def _routes(routes) -> Iterator[APIRoute]:  # type: ignore[no-untyped-def]
    for route in routes:
        inner = getattr(route, "original_router", None)  # FastAPI 0.162 keeps included routers nested
        if inner is not None:
            yield from _routes(inner.routes)
        elif isinstance(route, APIRoute):
            yield route


def _session_scopes(dependant) -> list[str]:  # type: ignore[no-untyped-def]
    out: list[str] = []
    for sub in dependant.dependencies:
        if sub.call is get_session:
            out.append(sub.scope or "request")
        out += _session_scopes(sub)
    return out


def test_every_write_route_has_a_decided_session_scope() -> None:
    seen: set[tuple[str, str]] = set()
    for route in _routes(create_app().routes):
        for method in sorted(route.methods - {"GET", "HEAD", "OPTIONS"}):
            key = (method, route.path)
            seen.add(key)
            if key in CRITICAL:
                # Every declaration must be function-scoped: FastAPI caches a dependency per (call, scope), so
                # same-scope declarations (route + require_probe) share one session; a mixed scope would open two.
                scopes = _session_scopes(route.dependant)
                assert scopes and set(scopes) == {"function"}, \
                    f"{key}: a critical write must commit before the response (function-scoped session only)"
            else:
                assert key in AUDITED_DEFERRED, f"new write route {key}: decide its session scope (P0 spec)"
    assert CRITICAL <= seen and AUDITED_DEFERRED <= seen  # the lists name real routes


# --- a real HTTP server ---------------------------------------------------------------------------------


@pytest_asyncio.fixture()
async def live(engine) -> AsyncIterator[httpx.AsyncClient]:  # type: ignore[no-untyped-def]
    import uvicorn

    from ghosttrace.wiring import set_container

    set_container(None)
    server = uvicorn.Server(uvicorn.Config(create_app(), host="127.0.0.1", port=0, log_level="warning",
                                           lifespan="off"))
    task = asyncio.create_task(server.serve())
    for _ in range(200):
        if server.started:
            break
        await asyncio.sleep(0.02)
    port = server.servers[0].sockets[0].getsockname()[1]
    async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=30.0) as client:
        yield client
    server.should_exit = True
    await task
    set_container(None)


@pytest.fixture()
def slow_commit(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    original = AsyncSession.commit

    async def delayed(self: AsyncSession) -> None:
        await asyncio.sleep(DELAY)
        await original(self)

    monkeypatch.setattr(AsyncSession, "commit", delayed)


@pytest.fixture(scope="session")
def lab_db(pg_server) -> str:  # type: ignore[no-untyped-def]
    return pg_server.create_database("gt_commit_before_response_lab")


async def _incident(session, settings) -> Incident:  # type: ignore[no-untyped-def]
    project = await ensure_default_project(session)
    now = datetime.now(UTC)
    incident = Incident(tenant_id=uuid.UUID(settings.tenant_id), project_id=project.uuid, fingerprint="p0-commit",
                        state="open", severity="P2", first_seen=now - timedelta(minutes=5), last_seen=now,
                        alert_count=1)
    session.add(incident)
    await session.commit()
    return incident  # type: ignore[no-any-return]


async def _count(session, column) -> int:  # type: ignore[no-untyped-def]
    session.expire_all()
    return int((await session.execute(select(func.count(column)))).scalar_one())


# --- R-1 / R-3: an immediate read sees the write ------------------------------------------------------------


async def test_incident_transition_is_visible_to_an_immediate_read(live, session, settings, slow_commit) -> None:
    inc = await _incident(session, settings)
    r = await live.post(f"/api/v1/incidents/{inc.id}/transitions", headers=AUTH["operator"],
                        json={"to_status": "investigating", "reason": "P0 immediate read", "expected_version": 1})
    assert r.status_code == 200, r.text
    detail = (await live.get(f"/api/v1/incidents/{inc.id}", headers=AUTH["viewer"])).json()
    assert detail["workflow_status"] == "investigating" and detail["row_version"] == 2


async def test_experiment_and_its_job_are_visible_to_an_immediate_read(live, session, settings, slow_commit) -> None:
    r = await live.post("/api/v1/lab/experiments", json={"scenario_id": "GT-F001"},
                        headers={**AUTH["operator"], "Idempotency-Key": "p0-exp-read-01"})
    assert r.status_code == 202, r.text
    exp = await live.get(f"/api/v1/lab/experiments/{r.json()['resource_id']}", headers=AUTH["viewer"])
    assert exp.status_code == 200 and exp.json()["step_job_id"] == r.json()["job_id"]
    job = await live.get(f"/api/v1/jobs/{r.json()['job_id']}", headers=AUTH["viewer"])
    assert job.status_code == 200


async def test_approval_is_visible_to_an_immediate_read(api, live, session, lab_db, tmp_path, monkeypatch,
                                                        settings) -> None:
    inc, patch, repo, faulty = await verified_patch(api, session, lab_db, tmp_path, monkeypatch, settings)
    original = AsyncSession.commit

    async def delayed(self: AsyncSession) -> None:
        await asyncio.sleep(DELAY)
        await original(self)

    monkeypatch.setattr(AsyncSession, "commit", delayed)  # after the seed, which commits a lot
    r = await live.post(f"/api/v1/patches/{patch['id']}/approvals",
                        headers={**AUTH["approver"], "Idempotency-Key": "p0-approve-01"},
                        json={"decision": "approved", "patch_digest": patch["diff_digest"],
                              "patch_version": patch["version"]})
    assert r.status_code == 201, r.text
    listed = (await live.get(f"/api/v1/patches/{patch['id']}/approvals", headers=AUTH["viewer"])).json()
    assert [a["id"] for a in listed] == [r.json()["id"]]


# --- R-4: an immediate retry with the same key replays -------------------------------------------------------


async def test_immediate_retry_with_the_same_key_replays(live, session, settings, slow_commit) -> None:
    headers = {**AUTH["operator"], "Idempotency-Key": "p0-exp-retry-01"}
    first = await live.post("/api/v1/lab/experiments", json={"scenario_id": "GT-F001"}, headers=headers)
    again = await live.post("/api/v1/lab/experiments", json={"scenario_id": "GT-F001"}, headers=headers)
    assert first.status_code == 202, first.text
    assert again.status_code == 202 and again.json() == first.json(), again.text
    assert await _count(session, LabExperiment.id) == 1 and await _count(session, Job.id) == 1


# --- R-2: a failed commit is not reported as success ---------------------------------------------------------


async def test_failed_commit_returns_500_and_leaves_no_trace(live, session, settings, monkeypatch) -> None:
    inc_id = (await _incident(session, settings)).id  # keep the id: _count() expires the instance
    audit_before = await _count(session, AuditEvent.id)
    original = AsyncSession.commit
    failing = {"on": True}

    async def maybe_fail(self: AsyncSession) -> None:
        if failing["on"]:
            raise RuntimeError("injected commit failure (P0 test)")
        await original(self)

    monkeypatch.setattr(AsyncSession, "commit", maybe_fail)
    r = await live.post(f"/api/v1/incidents/{inc_id}/transitions", headers=AUTH["operator"],
                        json={"to_status": "investigating", "reason": "P0 commit failure", "expected_version": 1})
    exp = await live.post("/api/v1/lab/experiments", json={"scenario_id": "GT-F001"},
                          headers={**AUTH["operator"], "Idempotency-Key": "p0-exp-fail-01"})
    failing["on"] = False
    assert r.status_code == 500 and r.json()["error"]["code"] == "internal_error", r.text
    assert exp.status_code == 500, exp.text
    # Everything of both requests rolled back: workflow, transitions, audit, experiment, job, idempotency record.
    session.expire_all()
    row = await session.get(Incident, inc_id)
    assert row is not None and (row.workflow_status, row.row_version) == ("detected", 1)
    assert await _count(session, IncidentTransition.id) == 0
    assert await _count(session, AuditEvent.id) == audit_before
    assert await _count(session, LabExperiment.id) == 0 and await _count(session, Job.id) == 0
    assert await _count(session, IdempotencyRecord.key) == 0
    assert (await chain.verify(session))["ok"] is True
    # The same key is free again: the retry runs for real instead of replaying a failure.
    retry = await live.post("/api/v1/lab/experiments", json={"scenario_id": "GT-F001"},
                            headers={**AUTH["operator"], "Idempotency-Key": "p0-exp-fail-01"})
    assert retry.status_code == 202, retry.text
    assert await _count(session, LabExperiment.id) == 1
    assert (await chain.verify(session))["ok"] is True


# --- second round: clients that act on the 2xx (requirements.md, "第二轮分类") ---------------------------


async def test_event_batch_failed_commit_is_not_acknowledged(live, session, settings, monkeypatch) -> None:
    """EventEmitter deletes its outbox on a complete 202 ACK, so a 202 before a failed commit loses the events."""
    from ghosttrace._vendor.layertrace.workloads.demo_agent.events import build_task_event
    from ghosttrace.db.models import Event

    batch = {"schema_version": "1.0", "events": [
        build_task_event("task.failed", "p0-task-1", {"agent": "support"}, service="support-agent",
                         instance_id="p0-support-agent-1")]}
    original = AsyncSession.commit
    failing = {"on": True}

    async def maybe_fail(self: AsyncSession) -> None:
        if failing["on"]:
            raise RuntimeError("injected commit failure (P0 test)")
        await original(self)

    monkeypatch.setattr(AsyncSession, "commit", maybe_fail)
    r = await live.post("/api/v1/events:batch", json=batch, headers=AUTH["ingest"])
    failing["on"] = False
    assert r.status_code == 500, r.text  # not a 202: the emitter keeps its outbox and retries
    assert await _count(session, Event.id) == 0
    again = await live.post("/api/v1/events:batch", json=batch, headers=AUTH["ingest"])
    assert again.status_code == 202 and again.json()["accepted"] == 1, again.text  # the retry stores it
    assert await _count(session, Event.id) == 1


async def test_a_provisioned_runner_can_use_its_credential_right_after_enrolling(live, session, settings, tmp_path,
                                                                                slow_commit) -> None:
    """RunnerAgent sends enroll-challenge -> register -> heartbeat back to back; runner auth only sees commits."""
    from ghosttrace.projects import ensure_default_target
    from ghosttrace.runner import attestation
    from ghosttrace.runner.agent import RunnerAgent, RunnerConfig
    from tests.integration.test_runner_identity import DOCKER_CAPS, SECRET, RealStandIn

    target = await ensure_default_target(session)
    await session.commit()
    key = tmp_path / "node.pem"
    provisioned = await live.post("/api/v1/runners", headers=AUTH["admin"], json={
        "name": "p0-runner", "executor_kind": "docker", "capabilities": ["docker", "lab.health_check"],
        "allowed_targets": [str(target.id)],
        "public_key": attestation.public_key_text(attestation.load_or_create_identity(key))})
    assert provisioned.status_code == 201, provisioned.text
    await asyncio.sleep(DELAY * 3)  # provisioning stays request-scoped (an admin step, not followed at once)
    agent = RunnerAgent(RunnerConfig(api_base=str(live.base_url), name="p0-runner", capabilities=DOCKER_CAPS,
                                     registration_secret=SECRET, identity_key=key), RealStandIn())
    await agent.register()  # enroll-challenge then register, immediately
    assert await agent.heartbeat([]) == []  # the new credential works at once
    assert await agent.claim() is None


async def test_a_revoked_runner_credential_stops_working_immediately(live, session, settings, slow_commit) -> None:
    """The console reports a revoke as done; the old credential must not authenticate after that response."""
    register = await live.post("/api/v1/runners/register", json={
        "registration_secret": "test-runner-registration-secret-0123", "name": "p0-revoke",
        "capabilities": ["simulated", "repro.run"], "executor_kind": "simulated", "version": "1"})
    assert register.status_code == 201, register.text
    cred = {"Authorization": f"Bearer {register.json()['credential']}"}
    await asyncio.sleep(DELAY * 3)  # isolate the revoke: the register race is covered by the test above
    assert (await live.post("/api/v1/runner/jobs/claim", json={}, headers=cred)).status_code == 204
    revoked = await live.post(f"/api/v1/runners/{register.json()['runner_id']}/revoke", headers=AUTH["admin"])
    assert revoked.status_code == 200, revoked.text
    assert (await live.post("/api/v1/runner/jobs/claim", json={}, headers=cred)).status_code == 401
