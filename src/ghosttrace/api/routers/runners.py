# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Remote lab runner endpoints (ADR-0007, M11).

Registration exchanges the registration secret for a scoped runner credential.
Runner credentials can only reach ``/api/v1/runner/*`` and only act on jobs
leased to that runner. Jobs are typed and validated; results are validated
against the protocol before any domain state changes.

ADR-0015: real runners are provisioned by an admin (``POST /runners``) with a
pinned node key and enroll with a signed challenge; a real result is accepted
only with a signed manifest that verifies against the job, the lease, the
result document and the uploaded artifacts.
"""

from __future__ import annotations

import asyncio
import hashlib
import subprocess
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Form, Response, UploadFile
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ghosttrace.api.auth import Principal, require_role, require_runner
from ghosttrace.api.errors import api_error
from ghosttrace.audit import chain
from ghosttrace.config import get_settings
from ghosttrace.db.models import Artifact, Job, Runner, Target
from ghosttrace.db.session import get_session
from ghosttrace.ingestion.redact import scrub_text
from ghosttrace.jobs import queue
from ghosttrace.lab.repository import GIT_BIN
from ghosttrace.runner import attestation, dispatch
from ghosttrace.runner.protocol import JOB_KINDS, PROTOCOL_VERSION, SHA_RE, RunnerResult
from ghosttrace.runner.registry import (
    ProvisioningError,
    RegistrationError,
    issue_enroll_nonce,
    provision_runner,
    register_runner,
    revoke_runner,
)

router = APIRouter(prefix="/api/v1", tags=["runners"])
ARTIFACT_TYPES = {"text/plain", "application/json", "application/x-ndjson"}


class RegisterIn(BaseModel):
    registration_secret: str = Field(min_length=16, max_length=512)
    name: str = Field(min_length=3, max_length=128, pattern=r"^[a-z0-9][a-z0-9\-\.]*$")
    capabilities: list[str] = Field(min_length=1, max_length=20)
    executor_kind: str = Field(pattern=r"^(docker|simulated)$")
    version: str = Field(min_length=1, max_length=64)
    labels: dict[str, str] = Field(default_factory=dict)
    allowed_targets: list[str] = Field(default_factory=list, max_length=50)
    max_concurrency: int = Field(default=1, ge=1, le=8)
    # ADR-0015: a provisioned runner with a node key answers the enrollment challenge.
    nonce: str | None = Field(default=None, min_length=16, max_length=128)
    signature: str | None = Field(default=None, min_length=16, max_length=256)


class ProvisionIn(BaseModel):
    name: str = Field(min_length=3, max_length=128, pattern=r"^[a-z0-9][a-z0-9\-\.]*$")
    executor_kind: str = Field(pattern=r"^(docker|simulated)$")
    capabilities: list[str] = Field(min_length=1, max_length=20)
    allowed_targets: list[uuid.UUID] = Field(default_factory=list, max_length=50)
    public_key: str | None = Field(default=None, min_length=40, max_length=1024,
                                   description="Ed25519 node public key (PEM or base64 of the raw 32 bytes)")
    labels: dict[str, str] = Field(default_factory=dict)
    max_concurrency: int = Field(default=1, ge=1, le=8)


class EnrollChallengeIn(BaseModel):
    registration_secret: str = Field(min_length=16, max_length=512)
    name: str = Field(min_length=3, max_length=128, pattern=r"^[a-z0-9][a-z0-9\-\.]*$")


class EnrollChallengeOut(BaseModel):
    runner_id: uuid.UUID
    nonce: str
    expires_at: datetime


class RegisterOut(BaseModel):
    runner_id: uuid.UUID
    credential: str
    credential_expires_at: datetime
    lease_seconds: int
    protocol_version: str


class RunnerOut(BaseModel):
    id: uuid.UUID
    name: str
    status: str
    capabilities: list[str]
    executor_kind: str
    version: str
    labels: dict[str, Any]
    allowed_targets: list[str]
    max_concurrency: int
    registered_at: datetime
    last_heartbeat_at: datetime | None
    credential_expires_at: datetime
    provisioned_by: str | None = None
    key_fingerprint: str | None = None
    running_jobs: int = 0


class HeartbeatIn(BaseModel):
    running_job_ids: list[uuid.UUID] = Field(default_factory=list, max_length=16)


class ClaimIn(BaseModel):
    kinds: list[str] | None = None


class LeaseIn(BaseModel):
    lease_token: str = Field(min_length=8, max_length=64)


class CompleteIn(LeaseIn):
    result: dict[str, Any]
    attestation: dict[str, Any] | None = Field(
        default=None, description="signed evidence manifest; required for real results (ADR-0015)")


class FailIn(LeaseIn):
    error: dict[str, Any]
    retryable: bool = False


async def _runner(session: AsyncSession, principal: Principal) -> Runner:
    runner = await session.get(Runner, uuid.UUID(str(principal.runner_id)))
    if runner is None or runner.status == "revoked":
        raise api_error(403, "runner_revoked", "runner credential is no longer valid")
    return runner


async def _leased(session: AsyncSession, runner: Runner, job_id: uuid.UUID) -> Job:
    job = await session.get(Job, job_id)
    if job is None or job.executor != "runner" or job.runner_id != runner.id:
        raise api_error(404, "not_found", "job not leased to this runner")
    return job


def runner_out(runner: Runner, running: int = 0) -> RunnerOut:
    return RunnerOut(**{k: getattr(runner, k) for k in RunnerOut.model_fields if k != "running_jobs"},
                     running_jobs=running)


@router.post("/runners", response_model=RunnerOut, status_code=201)
async def provision(
    body: ProvisionIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("admin"))],
) -> RunnerOut:
    """Admin pre-registration of a runner, its targets and its pinned node key (ADR-0015)."""

    for target_id in body.allowed_targets:
        target = await session.get(Target, target_id)
        if target is None or target.project_id != principal.project_id:
            raise api_error(422, "unknown_target", f"target {target_id} does not exist in this project")
        if body.executor_kind == "docker" and target.environment != "lab":
            raise api_error(422, "not_lab_target", "real runners only serve lab targets")
    try:
        runner = await provision_runner(
            session, name=body.name, executor_kind=body.executor_kind, capabilities=body.capabilities,
            allowed_targets=[str(t) for t in body.allowed_targets], public_key=body.public_key,
            actor_id=principal.actor_id, labels=body.labels, max_concurrency=body.max_concurrency)
    except ProvisioningError as exc:
        raise api_error(exc.status, exc.code, str(exc)) from exc
    await chain.append(session, actor_id=principal.actor_id, action="runner.provision", entity_type="runner",
                       entity_id=runner.id, details={"executor_kind": runner.executor_kind,
                                                     "capabilities": runner.capabilities,
                                                     "allowed_targets": runner.allowed_targets,
                                                     "key_fingerprint": runner.key_fingerprint})
    return runner_out(runner)


@router.post("/runners/enroll-challenge", response_model=EnrollChallengeOut, status_code=201)
async def enroll_challenge(body: EnrollChallengeIn,
                           session: Annotated[AsyncSession, Depends(get_session)]) -> EnrollChallengeOut:
    try:
        runner, nonce, expires = await issue_enroll_nonce(session, registration_secret=body.registration_secret,
                                                          name=body.name)
    except RegistrationError as exc:
        raise api_error(401, "registration_rejected", str(exc)) from exc
    return EnrollChallengeOut(runner_id=runner.id, nonce=nonce, expires_at=expires)


@router.post("/runners/register", response_model=RegisterOut, status_code=201)
async def register(body: RegisterIn, session: Annotated[AsyncSession, Depends(get_session)]) -> RegisterOut:
    try:
        runner, token = await register_runner(
            session, registration_secret=body.registration_secret, name=body.name, capabilities=body.capabilities,
            executor_kind=body.executor_kind, version=body.version, labels=body.labels,
            allowed_targets=body.allowed_targets, max_concurrency=body.max_concurrency,
            nonce=body.nonce, signature=body.signature)
    except RegistrationError as exc:
        # The consumed challenge must be persisted even though the request fails.
        await session.commit()
        raise api_error(401, "registration_rejected", str(exc)) from exc
    except ValueError as exc:
        raise api_error(422, "invalid_capabilities", str(exc)) from exc
    await chain.append(session, actor_id=f"runner:{body.name}", action="runner.register", entity_type="runner",
                       entity_id=runner.id, details={"executor_kind": runner.executor_kind,
                                                     "capabilities": runner.capabilities,
                                                     "provisioned": bool(runner.provisioned_by),
                                                     "key_fingerprint": runner.key_fingerprint})
    return RegisterOut(runner_id=runner.id, credential=token, credential_expires_at=runner.credential_expires_at,
                       lease_seconds=get_settings().runner_lease_seconds, protocol_version=PROTOCOL_VERSION)


@router.get("/runners", response_model=list[RunnerOut])
async def list_runners(
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("viewer"))],
) -> list[RunnerOut]:
    rows = (await session.execute(select(Runner).order_by(Runner.registered_at))).scalars().all()
    out = []
    for r in rows:
        running = (await session.execute(select(func.count(Job.id)).where(Job.runner_id == r.id,
                                                                          Job.status == "running"))).scalar_one()
        out.append(runner_out(r, int(running)))
    return out


@router.post("/runners/{runner_id}/revoke", response_model=RunnerOut)
async def revoke(
    runner_id: uuid.UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("admin"))],
) -> RunnerOut:
    try:
        runner = await revoke_runner(session, runner_id)
    except KeyError as exc:
        raise api_error(404, "not_found", "runner not found") from exc
    await chain.append(session, actor_id=principal.actor_id, action="runner.revoke", entity_type="runner",
                       entity_id=runner.id)
    return runner_out(runner)


@router.post("/runner/heartbeat")
async def runner_heartbeat(
    body: HeartbeatIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_runner())],
) -> dict[str, Any]:
    runner = await _runner(session, principal)
    runner.last_heartbeat_at = datetime.now(UTC)
    if runner.status == "offline":
        runner.status = "online"
    cancel = []
    if body.running_job_ids:
        rows = (await session.execute(select(Job.id).where(Job.id.in_(body.running_job_ids), Job.runner_id == runner.id,
                                                           Job.cancel_requested.is_(True)))).scalars().all()
        cancel = [str(j) for j in rows]
    await session.flush()
    return {"server_time": datetime.now(UTC).isoformat(), "cancel_job_ids": cancel, "status": runner.status}


@router.post("/runner/jobs/claim")
async def claim_job(
    body: ClaimIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_runner())],
) -> Response:
    runner = await _runner(session, principal)
    # Expire stale leases before counting: a job orphaned by a restarted runner is still "running" with an
    # expired lease and would otherwise block this runner's only slot forever (found on the lab host, RL-15).
    await queue.expire_leases(session, executor="runner")
    running = (await session.execute(select(func.count(Job.id)).where(Job.runner_id == runner.id,
                                                                      Job.status == "running"))).scalar_one()
    if int(running) >= runner.max_concurrency:
        return Response(status_code=204)
    kinds = [k for k in (body.kinds or JOB_KINDS) if k in JOB_KINDS and k in runner.capabilities]
    job = await queue.claim(session, executor="runner", owner=f"runner:{runner.name}",
                            lease_seconds=get_settings().runner_lease_seconds, kinds=kinds,
                            capabilities=runner.capabilities, target_ids=runner.allowed_targets or None,
                            runner_id=runner.id)
    runner.last_heartbeat_at = datetime.now(UTC)
    if job is None:
        return Response(status_code=204)
    await chain.append(session, actor_id=f"runner:{runner.name}", action="runner.claim", entity_type="job",
                       entity_id=job.id, details={"kind": job.kind, "attempt": job.attempts})
    import json

    return Response(status_code=200, media_type="application/json", content=json.dumps({
        "job_id": str(job.id), "kind": job.kind, "params": job.payload, "lease_token": job.lease_token,
        "lease_expires_at": job.lease_expires_at.isoformat() if job.lease_expires_at else None,
        "timeout_seconds": job.timeout_seconds, "attempt": job.attempts, "protocol_version": PROTOCOL_VERSION,
        "target_id": str(job.target_id) if job.target_id else None,
    }))


@router.post("/runner/jobs/{job_id}/heartbeat")
async def job_heartbeat(
    job_id: uuid.UUID, body: LeaseIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_runner())],
) -> dict[str, Any]:
    runner = await _runner(session, principal)
    job = await _leased(session, runner, job_id)
    try:
        cancel = await queue.heartbeat(session, job.id, body.lease_token, lease_seconds=get_settings().runner_lease_seconds)
    except queue.LeaseLost as exc:
        raise api_error(409, "lease_lost", str(exc)) from exc
    return {"cancel_requested": cancel}


@router.post("/runner/jobs/{job_id}/complete")
async def complete_job(
    job_id: uuid.UUID, body: CompleteIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_runner())],
) -> dict[str, Any]:
    runner = await _runner(session, principal)
    job = await _leased(session, runner, job_id)
    try:
        result = RunnerResult.model_validate(body.result)
    except ValidationError as exc:
        raise api_error(422, "invalid_result", "runner result violates the protocol", exc.errors()[:5]) from exc
    if runner.executor_kind == "simulated" and result.execution_mode != "simulated":
        raise api_error(422, "execution_mode_mismatch", "a simulated runner cannot report real execution")
    if job.status == "succeeded" and job.result == result.model_dump(mode="json"):
        return {"job_id": str(job.id), "status": job.status, "idempotent_replay": True}
    if job.lease_token != body.lease_token:
        raise api_error(409, "lease_lost", "lease not held")
    if result.execution_mode == "real":
        # ADR-0015: "real" is a claim, not evidence. Only a provisioned runner with a pinned node
        # key may report it, and only with a manifest that verifies against this job and lease.
        if not runner.provisioned_by or not runner.public_key or not runner.key_fingerprint:
            raise api_error(422, "attestation_required", "real results need a provisioned runner with a pinned node key")
        artifacts = (await session.execute(select(Artifact).where(Artifact.job_id == job.id))).scalars().all()
        record, problems = attestation.verify_attestation(body.attestation, attestation.Expected(
            runner_id=str(runner.id), key_fingerprint=runner.key_fingerprint, public_key=runner.public_key,
            job_id=str(job.id), job_kind=job.kind, attempt=job.attempts,
            target_id=str(job.target_id) if job.target_id else None, payload_digest=job.payload_digest,
            lease_token=body.lease_token, result_digest=attestation.result_digest(result.model_dump(mode="json")),
            started_at=job.started_at,
            artifacts={a.received_sha256: (str(a.id), a.kind) for a in artifacts if a.received_sha256}))
        if problems:
            await chain.append(session, actor_id=f"runner:{runner.name}", action="runner.attestation_rejected",
                               entity_type="job", entity_id=job.id, decision="rejected",
                               details={"problems": problems[:10], "key_fingerprint": runner.key_fingerprint})
            await session.commit()  # keep the audit record; the result itself is not accepted
            raise api_error(422, "attestation_invalid", "the signed evidence manifest does not verify",
                            {"problems": problems[:10]})
        job.attestation = record
    else:
        job.attestation = {"status": "not_applicable", "execution_mode": "simulated"}
    await session.flush()  # the domain hook reads job.attestation (ADR-0015)
    try:
        job = await dispatch.record_result(session, job, body.lease_token, result)
    except queue.LeaseLost as exc:
        raise api_error(409, "lease_lost", str(exc)) from exc
    return {"job_id": str(job.id), "status": job.status}


@router.post("/runner/jobs/{job_id}/fail")
async def fail_job(
    job_id: uuid.UUID, body: FailIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_runner())],
) -> dict[str, Any]:
    runner = await _runner(session, principal)
    job = await _leased(session, runner, job_id)
    error = {k: str(v)[:500] for k, v in body.error.items()}
    try:
        job = await dispatch.record_failure(session, job, body.lease_token, error, retryable=body.retryable)
    except queue.LeaseLost as exc:
        raise api_error(409, "lease_lost", str(exc)) from exc
    return {"job_id": str(job.id), "status": job.status}


@router.post("/runner/jobs/{job_id}/cancelled")
async def job_cancelled(
    job_id: uuid.UUID, body: LeaseIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_runner())],
) -> dict[str, Any]:
    runner = await _runner(session, principal)
    job = await _leased(session, runner, job_id)
    try:
        job = await queue.acknowledge_cancel(session, job.id, body.lease_token)
    except queue.LeaseLost as exc:
        raise api_error(409, "lease_lost", str(exc)) from exc
    hook = dispatch.RESULT_HOOKS.get(job.kind)
    if hook is not None:
        await hook(session, job, None, {"code": "cancelled"})
    return {"job_id": str(job.id), "status": job.status}


@router.post("/runner/jobs/{job_id}/artifacts", status_code=201)
async def upload_artifact(
    job_id: uuid.UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_runner())],
    lease_token: Annotated[str, Form(min_length=8, max_length=64)],
    kind: Annotated[str, Form(pattern=r"^[a-z_]{2,40}$")],
    file: Annotated[UploadFile, File()],
) -> dict[str, Any]:
    runner = await _runner(session, principal)
    job = await _leased(session, runner, job_id)
    if job.lease_token != lease_token:
        raise api_error(409, "lease_lost", "lease not held")
    settings = get_settings()
    content_type = (file.content_type or "").split(";")[0]
    if content_type not in ARTIFACT_TYPES:
        raise api_error(415, "unsupported_artifact_type", f"{content_type} not allowed")
    data = await file.read(settings.runner_max_artifact_bytes + 1)
    if len(data) > settings.runner_max_artifact_bytes:
        raise api_error(413, "artifact_too_large", "artifact exceeds the size limit")
    text = scrub_text(data.decode("utf-8", errors="replace"))  # redaction before persistence
    payload = text.encode()
    sha = hashlib.sha256(payload).hexdigest()
    root = settings.ghosttrace_artifact_root / str(job.id)
    root.mkdir(parents=True, exist_ok=True)
    safe_name = Path(file.filename or "artifact.txt").name[:120] or "artifact.txt"
    path = root / f"{sha[:16]}-{safe_name}"
    path.write_bytes(payload)
    row = Artifact(job_id=job.id, kind=kind, name=safe_name, content_type=content_type, size=len(payload), sha256=sha,
                   received_sha256=hashlib.sha256(data).hexdigest(), storage_path=str(path),
                   uploaded_by=f"runner:{runner.name}")
    session.add(row)
    await session.flush()
    return {"artifact_id": str(row.id), "sha256": sha, "size": len(payload), "redacted": payload != data}


def _make_bundle(repo: Path, sha: str) -> bytes:
    check = subprocess.run([GIT_BIN, "cat-file", "-e", f"{sha}^{{commit}}"], cwd=repo, capture_output=True, check=False)  # noqa: S603
    if check.returncode != 0:
        raise LookupError(sha)
    ref = f"refs/ghosttrace/bundle-{sha[:12]}"
    subprocess.run([GIT_BIN, "update-ref", ref, sha], cwd=repo, capture_output=True, check=True)  # noqa: S603
    try:
        return subprocess.run([GIT_BIN, "bundle", "create", "-", ref], cwd=repo, capture_output=True,  # noqa: S603
                              check=True, timeout=60).stdout
    finally:
        subprocess.run([GIT_BIN, "update-ref", "-d", ref], cwd=repo, capture_output=True, check=False)  # noqa: S603


@router.get("/runner/lab-repo/bundle")
async def lab_repo_bundle(
    sha: str,
    target_id: uuid.UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_runner())],
) -> Response:
    """Git bundle of one commit of the authorized lab repository (no arbitrary git URLs)."""

    runner = await _runner(session, principal)
    if runner.allowed_targets and str(target_id) not in runner.allowed_targets:
        raise api_error(403, "forbidden", "target not allowed for this runner")
    if not SHA_RE.fullmatch(sha):
        raise api_error(422, "invalid_sha", "full 40-hex SHA required")
    target = await session.get(Target, target_id)
    if target is None or not target.lab_repo_path or target.environment != "lab":
        raise api_error(404, "not_found", "lab repository not found")
    try:
        bundle = await asyncio.to_thread(_make_bundle, Path(target.lab_repo_path), sha)
    except LookupError as exc:
        raise api_error(404, "not_found", "commit not in the lab repository") from exc
    return Response(content=bundle, media_type="application/octet-stream",
                    headers={"X-Lab-Commit": sha, "X-Bundle-Sha256": hashlib.sha256(bundle).hexdigest()})
