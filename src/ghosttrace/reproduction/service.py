# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Reproduction orchestration and result normalisation (PRD FR-05).

Result vocabulary: reproduced / not_reproduced / flaky / blocked / inconclusive
(+ NOT_RUN before execution). Only a **real** runner result that reproduces the
expected signature in every run moves the incident to ``reproduced``;
simulated results are stored and shown as simulated, never as proof.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from ghosttrace.audit import chain
from ghosttrace.db.models import Diagnosis, FaultSample, Incident, Job, Reproduction, Target
from ghosttrace.domain.ports import RunnerJobSpec
from ghosttrace.incidents import workflow
from ghosttrace.reproduction.manifest import build_manifest, digest
from ghosttrace.runner.attestation import is_attested
from ghosttrace.runner.dispatch import RunnerDispatcher, on_result
from ghosttrace.runner.protocol import FailureSignature, RunnerResult, RunOutcome


def _same_route(observed: str | None, expected: str) -> bool:
    if observed is None:
        return False
    def norm(value: str) -> str:
        return value.split("?", 1)[0].rstrip("/") or "/"
    return norm(observed) == norm(expected)


def _same_file(observed: str | None, expected: str) -> bool:
    """Same source file across path roots (container ``/app/src/x/y.py`` vs repo ``src/x/y.py``).

    Trailing path segments are compared: they must cover the whole shorter path, or at least
    three segments (package/module/file) — a bare basename collision is not enough.
    """

    if not observed:
        return False
    a = [p for p in observed.replace("\\", "/").split("/") if p not in ("", ".")]
    b = [p for p in expected.replace("\\", "/").split("/") if p not in ("", ".")]
    if not a or not b:
        return False
    common = 0
    for x, y in zip(reversed(a), reversed(b), strict=False):
        if x != y:
            break
        common += 1
    return common >= 1 and (common == min(len(a), len(b)) or common >= 3)


def matches(run: RunOutcome, sig: FailureSignature) -> bool:
    """Every field the signature sets must match the replay; a field the replay did not report fails."""

    checks = [
        sig.http_status is None or run.http_status == sig.http_status,
        sig.exception_type is None or run.exception_type == sig.exception_type,
        sig.top_frame_function is None or run.top_frame_function == sig.top_frame_function,
        sig.route is None or _same_route(run.route, sig.route),
        sig.top_frame_file is None or _same_file(run.top_frame_file, sig.top_frame_file),
    ]
    return all(checks)


def classify(runs: list[RunOutcome], sig: FailureSignature, expected_runs: int) -> str:
    """Fail closed: exactly ``expected_runs`` replays (indices 0..n-1) and a specific signature."""

    if not runs or sorted(r.run_index for r in runs) != list(range(expected_runs)):
        return "inconclusive"
    if sig.http_status is None and sig.exception_type is None:
        return "inconclusive"  # a signature that matches every run proves nothing
    hits = sum(1 for r in runs if matches(r, sig))
    if hits == len(runs):
        return "reproduced"
    if hits == 0:
        return "not_reproduced"
    return "flaky"


async def create_reproduction(session: AsyncSession, incident: Incident, diagnosis: Diagnosis, *, actor_id: str,
                              project_id: str, runs: int = 3, idempotency_key: str | None = None) -> Reproduction:
    target = await session.get(Target, incident.target_id) if incident.target_id else None
    if target is None:
        raise ValueError("incident has no target")
    if target.environment != "lab":
        raise PermissionError("reproduction runs only for lab targets")
    manifest = await build_manifest(session, incident, diagnosis, target, runs=runs)
    manifest_json = manifest.model_dump(mode="json")
    sample = FaultSample(incident_id=incident.id, target_id=target.id, scenario_id=manifest.fault_condition.get("scenario_id"),
                         name=f"{incident.title} @ {manifest.source_commit[:10]}", trace_id=incident.trace_id,
                         input_snapshot=manifest_json["input"], snapshot_digest=digest(manifest_json["input"]),
                         failure_signature=manifest_json["expected_failure"], source_type="live_execution",
                         created_by=actor_id)
    session.add(sample)
    await session.flush()
    repro = Reproduction(incident_id=incident.id, diagnosis_id=diagnosis.id, fault_sample_id=sample.id,
                         manifest=manifest_json, manifest_digest=digest(manifest_json), mode=manifest.mode,
                         execution_mode="real", source_commit=manifest.source_commit, status="queued",
                         result="NOT_RUN", steps=manifest.steps, created_by=actor_id)
    session.add(repro)
    await session.flush()
    job_id = await RunnerDispatcher(session).submit(
        RunnerJobSpec(kind="repro.run", params={"reproduction_id": str(repro.id), "manifest": manifest_json},
                      target_id=str(target.id), timeout_seconds=manifest.timeout_seconds * manifest.runs + 120),
        owner_id=actor_id, project_id=project_id, idempotency_key=idempotency_key,
    )
    repro.job_id = job_id
    await chain.append(session, actor_id=actor_id, action="reproduction.requested", entity_type="reproduction",
                       entity_id=repro.id, details={"incident_id": str(incident.id), "manifest_digest": repro.manifest_digest,
                                                    "source_commit": repro.source_commit, "job_id": str(job_id)})
    await session.flush()
    return repro


@on_result("repro.run")
async def apply_reproduction_result(session: AsyncSession, job: Job, result: RunnerResult | None,
                                    error: dict[str, Any] | None) -> None:
    repro = await session.get(Reproduction, uuid.UUID(job.payload["reproduction_id"]))
    if repro is None:
        return
    repro.completed_at = datetime.now(UTC)
    if result is None or result.status != "succeeded":
        repro.status, repro.result = "failed", "blocked"
        repro.runs = [{"error": error or (result.error if result else None)}]
        await chain.append(session, actor_id="ghosttrace:runner", action="reproduction.blocked",
                           entity_type="reproduction", entity_id=repro.id, decision="blocked",
                           details={"error": {k: str(v)[:200] for k, v in (error or {}).items()}})
        return
    sig = FailureSignature.model_validate(repro.manifest["expected_failure"])
    repro.execution_mode = result.execution_mode
    repro.runs = [r.model_dump(mode="json") for r in result.runs]
    repro.environment_digest = digest(result.environment.model_dump(mode="json")) if result.environment else None
    repro.result = classify(list(result.runs), sig, int(repro.manifest["runs"]))
    env = result.environment
    if repro.result == "reproduced" and (env is None or env.source_commit != repro.manifest["source_commit"]):
        repro.result = "inconclusive"  # no proof the replays ran the manifest's commit
    repro.status = "completed"
    attested = is_attested(job)
    await chain.append(session, actor_id="ghosttrace:runner", action="reproduction.completed", entity_type="reproduction",
                       entity_id=repro.id, decision=repro.result,
                       details={"execution_mode": result.execution_mode, "runs": len(result.runs), "attested": attested,
                                "manifest_digest": (job.attestation or {}).get("manifest_digest")})
    incident = await session.get(Incident, repro.incident_id)
    # ADR-0015: only an attested real result moves the workflow; execution_mode alone is a claim.
    if (incident is not None and repro.result == "reproduced" and result.execution_mode == "real" and attested
            and incident.workflow_status == "investigating"):
        await workflow.transition(session, incident, "reproduced", actor_id="ghosttrace:runner",
                                  reason=f"failure reproduced {len(result.runs)}/{len(result.runs)} times in the lab",
                                  basis={"reproduction_id": str(repro.id), "manifest_digest": repro.manifest_digest})
    await session.flush()
