# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Runner node identity and attested results (ADR-0015, review finding P1-05).

Real Ed25519 keys, the real API and real PostgreSQL. The "docker" executor here is a stand-in
that returns a real-mode result without running anything: these tests prove what the control
plane accepts as evidence, not that a sandbox ran (that is RL-06, NOT_RUN).
"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from ghosttrace.api.app import create_app
from ghosttrace.db.models import Artifact, AuditEvent, Job, Runner
from ghosttrace.domain.ports import RunnerJobSpec
from ghosttrace.runner import attestation
from ghosttrace.runner.agent import RunnerAgent, RunnerConfig
from ghosttrace.runner.dispatch import RunnerDispatcher
from ghosttrace.runner.executors.base import ClaimedJob, ExecutionContext
from ghosttrace.runner.protocol import RunnerResult
from tests.conftest import AUTH

pytestmark = [pytest.mark.pg, pytest.mark.integration, pytest.mark.security]
SECRET = "test-runner-registration-secret-0123"
DOCKER_CAPS = ["docker", "lab.health_check", "repro.run", "verify.run"]


class RealStandIn:
    """kind=docker executor that only reports; it uploads one artifact like a real job would."""

    kind = "docker"

    async def execute(self, job: ClaimedJob, ctx: ExecutionContext) -> RunnerResult:
        await ctx.upload_artifact("health_log", "health.json", b'{"order-api": "healthy"}')
        return RunnerResult(execution_mode="real", status="succeeded", lab={"health": {"order-api": {"health": "healthy"}}})

    async def host_claims(self) -> dict[str, Any]:
        return {"docker": {"ID": "TEST-DAEMON", "ServerVersion": "test"}}


def real_agent(name: str, key: Path, caps: list[str] | None = None) -> RunnerAgent:
    return RunnerAgent(RunnerConfig(api_base="http://gt.test", name=name, capabilities=caps or DOCKER_CAPS,
                                    registration_secret=SECRET, identity_key=key),
                       RealStandIn(), transport=httpx.ASGITransport(app=create_app()))


async def target_id(api) -> str:  # type: ignore[no-untyped-def]
    return str((await api.get("/api/v1/targets", headers=AUTH["viewer"])).json()["items"][0]["id"])


async def provision(api, name: str, key: Path, targets: list[str], **extra: Any) -> httpx.Response:  # type: ignore[no-untyped-def]
    public = attestation.public_key_text(attestation.load_or_create_identity(key))
    body = {"name": name, "executor_kind": "docker", "capabilities": ["docker", "lab.health_check"],
            "allowed_targets": targets, "public_key": public, **extra}
    return await api.post("/api/v1/runners", json=body, headers=AUTH["admin"])  # type: ignore[no-any-return]


async def health_job(session, target: str) -> uuid.UUID:  # type: ignore[no-untyped-def]
    job_id = await RunnerDispatcher(session).submit(
        RunnerJobSpec(kind="lab.health_check", target_id=target, timeout_seconds=60, params={"services": ["order-api"]}),
        owner_id="test-operator", project_id="default")
    await session.commit()
    return job_id


async def test_real_runners_cannot_register_themselves(api, settings) -> None:
    body = {"registration_secret": SECRET, "name": "rogue-docker", "capabilities": ["docker", "verify.run"],
            "executor_kind": "docker", "version": "1"}
    r = await api.post("/api/v1/runners/register", json=body)
    assert r.status_code == 401 and "provisioned" in r.json()["error"]["message"]
    # Even where simulated self-registration is allowed, the docker capability is never granted to one.
    smuggle = await api.post("/api/v1/runners/register", json={**body, "name": "rogue-sim2", "executor_kind": "simulated"})
    assert smuggle.status_code == 422 and smuggle.json()["error"]["code"] == "invalid_capabilities"
    from ghosttrace.config import set_settings

    set_settings(settings.model_copy(update={"runner_allow_simulated_self_registration": False}))  # the default
    sim = await api.post("/api/v1/runners/register", json={**body, "name": "rogue-sim", "executor_kind": "simulated",
                                                            "capabilities": ["simulated"]})
    assert sim.status_code == 401 and "disabled" in sim.json()["error"]["message"]


async def test_provisioning_is_admin_only_and_strict(api, tmp_path) -> None:
    key = tmp_path / "node.pem"
    tid = await target_id(api)
    public = attestation.public_key_text(attestation.load_or_create_identity(key))
    base = {"name": "lab-runner-a", "executor_kind": "docker", "capabilities": ["docker", "lab.health_check"],
            "allowed_targets": [tid], "public_key": public}
    assert (await api.post("/api/v1/runners", json=base, headers=AUTH["operator"])).status_code == 403
    no_key = await api.post("/api/v1/runners", json={**base, "public_key": None}, headers=AUTH["admin"])
    assert no_key.status_code == 422 and no_key.json()["error"]["code"] == "public_key_required"
    no_targets = await api.post("/api/v1/runners", json={**base, "allowed_targets": []}, headers=AUTH["admin"])
    assert no_targets.status_code == 422 and no_targets.json()["error"]["code"] == "targets_required"
    unknown = await api.post("/api/v1/runners", json={**base, "allowed_targets": [str(uuid.uuid4())]}, headers=AUTH["admin"])
    assert unknown.status_code == 422 and unknown.json()["error"]["code"] == "unknown_target"
    bad_key = await api.post("/api/v1/runners", json={**base, "public_key": "A" * 44}, headers=AUTH["admin"])
    assert bad_key.status_code == 422
    ok = await api.post("/api/v1/runners", json=base, headers=AUTH["admin"])
    assert ok.status_code == 201, ok.text
    out = ok.json()
    assert out["key_fingerprint"] == attestation.fingerprint(public) and out["provisioned_by"]
    assert out["status"] == "offline" and out["allowed_targets"] == [tid]
    again = await api.post("/api/v1/runners", json={**base, "name": "lab-runner-b"}, headers=AUTH["admin"])
    assert again.status_code == 409 and again.json()["error"]["code"] == "key_in_use"


async def test_enrollment_needs_the_pinned_key_and_keeps_the_admin_scope(api, session, tmp_path) -> None:
    key = tmp_path / "node.pem"
    tid = await target_id(api)
    assert (await provision(api, "lab-runner-e", key, [tid])).status_code == 201
    # Secret alone is not enough for a provisioned runner.
    plain = await api.post("/api/v1/runners/register", json={
        "registration_secret": SECRET, "name": "lab-runner-e", "capabilities": ["docker"], "executor_kind": "docker",
        "version": "1"})
    assert plain.status_code == 401
    # A different key cannot answer the challenge, and the challenge is single use.
    impostor = real_agent("lab-runner-e", tmp_path / "other.pem")
    with pytest.raises(httpx.HTTPStatusError) as exc:
        await impostor.register()
    assert exc.value.response.status_code == 401
    # The real node enrolls; asking for more capabilities or targets changes nothing.
    node = real_agent("lab-runner-e", key, caps=["docker", "lab.health_check", "verify.run", "lab.apply_patch"])
    node.config.allowed_targets = [str(uuid.uuid4())]
    data = await node.register()
    runner = await session.get(Runner, uuid.UUID(data["runner_id"]))
    await session.refresh(runner)
    assert runner.capabilities == ["docker", "lab.health_check"] and runner.allowed_targets == [tid]
    assert runner.status == "online" and runner.enroll_nonce_hash is None
    trail = (await session.execute(select(AuditEvent.action).where(AuditEvent.entity_id == str(runner.id)))).scalars().all()
    assert "runner.provision" in trail and "runner.register" in trail


async def test_real_result_needs_a_valid_signed_manifest(api, session, tmp_path) -> None:
    key = tmp_path / "node.pem"
    tid = await target_id(api)
    assert (await provision(api, "lab-runner-m", key, [tid])).status_code == 201
    node = real_agent("lab-runner-m", key)
    await node.register()
    cred = {"Authorization": f"Bearer {node.credential}"}
    await health_job(session, tid)
    job = await node.claim()
    assert job is not None
    uploaded = [{"kind": "health_log", "name": "health.json", "sha256": attestation.sha256_hex(b"log")}]
    await node.upload_artifact(job, "health_log", "health.json", b"log")
    result = RunnerResult(execution_mode="real", status="succeeded", lab={"health": {"order-api": {"health": "healthy"}}})
    good = await node._attest(job, result, uploaded)
    complete = f"/api/v1/runner/jobs/{job.job_id}/complete"

    missing = await api.post(complete, headers=cred, json={"lease_token": job.lease_token, "result": result.model_dump(mode="json")})
    assert missing.status_code == 422 and missing.json()["error"]["code"] == "attestation_invalid"

    forged = result.model_copy(update={"lab": {"health": {"order-api": {"health": "unhealthy-but-claimed"}}}})
    changed = await api.post(complete, headers=cred, json={"lease_token": job.lease_token,
                                                           "result": forged.model_dump(mode="json"), "attestation": good})
    assert changed.status_code == 422
    assert any("result_digest" in p for p in changed.json()["error"]["details"]["problems"])

    other_key = attestation.load_or_create_identity(tmp_path / "other.pem")
    resigned = attestation.sign_manifest(other_key, good["manifest"])
    wrong_key = await api.post(complete, headers=cred, json={"lease_token": job.lease_token,
                                                             "result": result.model_dump(mode="json"), "attestation": resigned})
    assert wrong_key.status_code == 422
    assert any("signature" in p for p in wrong_key.json()["error"]["details"]["problems"])

    ghost = await node._attest(job, result, [*uploaded, {"kind": "health_log", "name": "x", "sha256": "0" * 64}])
    unknown_artifact = await api.post(complete, headers=cred, json={
        "lease_token": job.lease_token, "result": result.model_dump(mode="json"), "attestation": ghost})
    assert unknown_artifact.status_code == 422

    accepted = await api.post(complete, headers=cred, json={"lease_token": job.lease_token,
                                                            "result": result.model_dump(mode="json"), "attestation": good})
    assert accepted.status_code == 200, accepted.text
    row = await session.get(Job, uuid.UUID(job.job_id))
    await session.refresh(row)
    assert attestation.is_attested(row) and row.attestation["key_fingerprint"] == attestation.fingerprint(
        attestation.load_or_create_identity(key))
    artifact = (await session.execute(select(Artifact).where(Artifact.job_id == row.id))).scalar_one()
    assert row.attestation["artifact_ids"] == [str(artifact.id)] and artifact.received_sha256 == attestation.sha256_hex(b"log")
    assert row.attestation["manifest"]["host"]["docker"]["ID"] == "TEST-DAEMON"
    rejected = (await session.execute(select(AuditEvent).where(AuditEvent.action == "runner.attestation_rejected",
                                                               AuditEvent.entity_id == str(row.id)))).scalars().all()
    assert len(rejected) == 4


async def test_agent_attests_real_results_end_to_end(api, session, tmp_path) -> None:
    key = tmp_path / "node.pem"
    tid = await target_id(api)
    assert (await provision(api, "lab-runner-x", key, [tid])).status_code == 201
    node = real_agent("lab-runner-x", key)
    job_id = await health_job(session, tid)
    out = await node.run_once()
    assert out is not None and out["status"] == "succeeded"
    row = await session.get(Job, job_id)
    await session.refresh(row)
    assert attestation.is_attested(row) and len(row.attestation["artifact_ids"]) == 1


async def test_provisioned_runner_never_sees_other_targets(api, session, tmp_path) -> None:
    key = tmp_path / "node.pem"
    tid = await target_id(api)
    other = await api.post("/api/v1/targets", headers=AUTH["operator"], json={
        "name": "other-lab", "kind": "generic_otel", "environment": "lab", "code_ref": str(tmp_path),
        "allowed_paths": ["src"]})
    assert other.status_code == 201, other.text
    assert (await provision(api, "lab-runner-t", key, [tid])).status_code == 201
    node = real_agent("lab-runner-t", key)
    await node.register()
    await health_job(session, other.json()["id"])
    assert await node.claim() is None  # the job for the other target stays queued
    bundle = await api.get("/api/v1/runner/lab-repo/bundle", params={"sha": "0" * 40, "target_id": other.json()["id"]},
                           headers={"Authorization": f"Bearer {node.credential}"})
    assert bundle.status_code == 403
