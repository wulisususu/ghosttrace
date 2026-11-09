# SPDX-License-Identifier: Apache-2.0
# Provenance: upstream-adapted
# Upstream: LayerTrace@2c500731c4011d1a0d510856ae82956e54cec531:apps/control_plane/scenarios/executor.py
#   (snapshot → inject → record restore actions + deadline; enforce_deadlines; restore_failed path)
#   and scenarios/authorization.py (lab authorization gate).
# Changes: GhostTrace scenarios (code/config faults committed to the authorized lab repo, fault
#   files, prompt injection), runner jobs instead of a local port, per-scenario TTL (ADR-0005).
"""Fault Lab experiments (PRD §7.1, FR-10.7) — FaultInjector port implementation.

Rules: LAB_ENABLED and a lab target are required; one live experiment per
target; TTL bounded per scenario; the original state is snapshotted before any
change; restores are idempotent; an independent deadline sweep (worker) restores
expired experiments; a failed restore is ``restore_failed`` with manual steps.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ghosttrace.audit import chain
from ghosttrace.config import get_settings
from ghosttrace.db.models import Job, LabExperiment, Target
from ghosttrace.domain.ports import RunnerJobSpec
from ghosttrace.lab.repository import GitError, LabRepo, init_lab_repo
from ghosttrace.reproduction.scenarios import FaultScenario, fault_patch_text, load_scenarios
from ghosttrace.runner.attestation import is_attested
from ghosttrace.runner.dispatch import RunnerDispatcher, on_result
from ghosttrace.runner.protocol import RunnerResult

LIVE = ("preparing", "running", "restoring")


class LabError(PermissionError):
    def __init__(self, code: str, message: str, status: int = 409) -> None:
        super().__init__(message)
        self.code = code
        self.status = status


def max_ttl(scenario: FaultScenario) -> int:
    settings = get_settings()
    return settings.lab_code_fault_max_ttl_seconds if scenario.is_code_fault else settings.lab_max_ttl_seconds


def _repo(target: Target) -> LabRepo:
    if not target.lab_repo_path:
        raise LabError("no_lab_repo", "target has no authorized lab repository")
    return init_lab_repo(get_settings().lab_target_source, Path(target.lab_repo_path))


async def start_experiment(session: AsyncSession, target: Target, scenario_id: str, *, actor_id: str, project_id: str,
                           ttl_seconds: int | None = None, idempotency_key: str | None = None) -> LabExperiment:
    settings = get_settings()
    if not settings.lab_enabled:
        raise LabError("lab_disabled", "LAB_ENABLED is false")
    if target.environment != "lab":
        raise LabError("not_lab_target", "faults can only be injected into lab targets", 403)
    scenario = load_scenarios().get(scenario_id)
    if scenario is None:
        raise LabError("unknown_scenario", f"unknown scenario {scenario_id}", 404)
    if scenario.requires_real_model:
        raise LabError("requires_real_model", f"{scenario_id} needs a real model-driven agent in the lab")
    live = (await session.execute(select(LabExperiment).where(LabExperiment.target_id == target.id,
                                                              LabExperiment.status.in_(LIVE)))).scalars().first()
    if live is not None:
        raise LabError("experiment_running", f"experiment {live.id} is still {live.status}; restore it first")
    ttl = min(int(ttl_seconds or scenario.ttl_seconds), max_ttl(scenario))
    baseline: dict[str, Any] = {"scenario": scenario_id, "kind": scenario.kind, "service": scenario.service}
    lab_commit = None
    if scenario.is_code_fault:
        repo = _repo(target)
        try:
            baseline["baseline_commit"] = repo.head()
            lab_commit = repo.commit_patch(fault_patch_text(scenario), f"lab fault {scenario_id}")
        except GitError as exc:
            raise LabError("fault_patch_failed", f"fault patch does not apply to the lab repository: {exc}") from exc
    now = datetime.now(UTC)
    experiment = LabExperiment(target_id=target.id, scenario_id=scenario_id, target_ref={"label": "ghosttrace.lab=true",
                               "service": scenario.service}, baseline_state=baseline, ttl_seconds=ttl,
                               deadline=now + timedelta(seconds=ttl), status="preparing", execution_mode="real",
                               created_by=actor_id, inject_result={"faulty_commit": lab_commit} if lab_commit else {})
    session.add(experiment)
    await session.flush()
    params: dict[str, Any] = {"experiment_id": str(experiment.id), "scenario_id": scenario_id,
                              "service": scenario.service, "ttl_seconds": ttl, "kind": scenario.kind,
                              "lab_commit": lab_commit}
    if scenario.kind == "fault_file":
        params["fault_file"] = dict(scenario.extra.get("fault_file") or {})
    if scenario.kind == "prompt_injection":
        params["note"] = {"order_id": scenario.extra.get("note_order_id"), "text": scenario.extra.get("note_text")}
    experiment.inject_job_id = await RunnerDispatcher(session).submit(
        RunnerJobSpec(kind="lab.inject_fault", target_id=str(target.id), timeout_seconds=900, params=params),
        owner_id=actor_id, project_id=project_id, idempotency_key=idempotency_key)
    await chain.append(session, actor_id=actor_id, action="lab.inject_requested", entity_type="lab_experiment",
                       entity_id=experiment.id, details={"scenario": scenario_id, "ttl_seconds": ttl,
                                                         "deadline": experiment.deadline.isoformat(),
                                                         "lab_commit": lab_commit})
    await session.flush()
    return experiment


async def restore_experiment(session: AsyncSession, experiment: LabExperiment, *, actor_id: str, project_id: str,
                             reason: str = "manual restore") -> LabExperiment:
    if experiment.status in ("restored", "cancelled"):
        return experiment  # idempotent
    if experiment.status == "restoring" and experiment.restore_job_id:
        job = await session.get(Job, experiment.restore_job_id)
        if job is not None and job.status in ("queued", "running"):
            return experiment
    target = await session.get(Target, experiment.target_id)
    assert target is not None
    scenario = load_scenarios().get(experiment.scenario_id)
    kind = experiment.baseline_state.get("kind", scenario.kind if scenario else "fault_file")
    lab_commit = None
    if kind in ("code_patch", "config_patch"):
        try:
            lab_commit = _repo(target).restore_tree(experiment.baseline_state["baseline_commit"],
                                                    f"lab restore {experiment.scenario_id} ({reason})")
        except (GitError, KeyError) as exc:
            experiment.status = "restore_failed"
            experiment.failure_reason = f"lab repository restore failed: {exc}"
            await session.flush()
            return experiment
    experiment.status = "restoring"
    experiment.restore_job_id = await RunnerDispatcher(session).submit(
        RunnerJobSpec(kind="lab.restore_fault", target_id=str(target.id), timeout_seconds=900, params={
            "experiment_id": str(experiment.id), "scenario_id": experiment.scenario_id,
            "service": experiment.baseline_state.get("service", "order-api"), "kind": kind, "lab_commit": lab_commit,
            "baseline_state": {k: v for k, v in experiment.baseline_state.items() if isinstance(v, str | int)}}),
        owner_id=actor_id, project_id=project_id, idempotency_key=f"restore:{experiment.id}:{uuid.uuid4().hex[:8]}")
    await chain.append(session, actor_id=actor_id, action="lab.restore_requested", entity_type="lab_experiment",
                       entity_id=experiment.id, details={"reason": reason, "lab_commit": lab_commit})
    await session.flush()
    return experiment


async def enforce_deadlines(session: AsyncSession) -> int:
    """Independent watchdog sweep: restore every live experiment past its deadline."""

    now = datetime.now(UTC)
    rows = (await session.execute(select(LabExperiment).where(LabExperiment.status.in_(("preparing", "running")),
                                                              LabExperiment.deadline <= now))).scalars().all()
    for experiment in rows:
        await restore_experiment(session, experiment, actor_id="ghosttrace:watchdog", project_id="prj_demo",
                                 reason="TTL expired")
    return len(rows)


@on_result("lab.inject_fault")
async def inject_result(session: AsyncSession, job: Job, result: RunnerResult | None, error: dict[str, Any] | None) -> None:
    experiment = await session.get(LabExperiment, uuid.UUID(job.payload["experiment_id"]))
    if experiment is None:
        return
    if result is not None and result.status == "succeeded":
        experiment.status = "running"
        experiment.execution_mode = result.execution_mode
        experiment.inject_result = {**experiment.inject_result, **dict(result.lab), "execution_mode": result.execution_mode,
                                    "attested": is_attested(job)}  # ADR-0015
        await chain.append(session, actor_id="ghosttrace:runner", action="lab.injected", entity_type="lab_experiment",
                           entity_id=experiment.id, decision=result.execution_mode, details=dict(result.lab))
        return
    experiment.status = "failed"
    experiment.failure_reason = str((error or (result.error if result else None) or {}).get("code", "inject failed"))
    await chain.append(session, actor_id="ghosttrace:runner", action="lab.inject_failed", entity_type="lab_experiment",
                       entity_id=experiment.id, decision="failed")
    # Undo any lab-repository change made for the injection.
    if experiment.baseline_state.get("baseline_commit"):
        await restore_experiment(session, experiment, actor_id="ghosttrace:runner", project_id=job.project_id,
                                 reason="injection failed")


@on_result("lab.restore_fault")
async def restore_result(session: AsyncSession, job: Job, result: RunnerResult | None, error: dict[str, Any] | None) -> None:
    experiment = await session.get(LabExperiment, uuid.UUID(job.payload["experiment_id"]))
    if experiment is None:
        return
    experiment.ended_at = datetime.now(UTC)
    if result is not None and result.status == "succeeded" and result.lab.get("restore_verified"):
        experiment.status = "restored"
        experiment.restore_evidence = {**dict(result.lab), "execution_mode": result.execution_mode,
                                       "attested": is_attested(job)}  # ADR-0015
        await chain.append(session, actor_id="ghosttrace:runner", action="lab.restored", entity_type="lab_experiment",
                           entity_id=experiment.id, decision=result.execution_mode)
        return
    experiment.status = "restore_failed"
    experiment.failure_reason = str((error or (result.error if result else None) or {}).get("code", "restore not verified"))
    experiment.restore_evidence = {
        "manual_steps": [
            "python examples/customer-support-agent/faults/<scenario>/restore.py --lab-repo <LAB_REPO_PATH> --baseline <baseline_commit>",
            "docker compose -p ghosttrace-lab -f deploy/lab-host/compose.lab.yaml up -d --build --no-deps <service>",
            "remove /var/lib/support-lab/fault.json from the labelled container if present; reseed notes",
        ],
        "baseline_state": experiment.baseline_state,
    }
    await chain.append(session, actor_id="ghosttrace:runner", action="lab.restore_failed", entity_type="lab_experiment",
                       entity_id=experiment.id, decision="restore_failed")
