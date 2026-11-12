# SPDX-License-Identifier: Apache-2.0
# Provenance: upstream-adapted
# Upstream: LayerTrace@2c500731c4011d1a0d510856ae82956e54cec531:apps/control_plane/scenarios/executor.py
#   (snapshot → inject → record restore actions + deadline; enforce_deadlines; restore_failed path)
#   and scenarios/authorization.py (lab authorization gate).
# Changes: GhostTrace scenarios (code/config faults committed to the authorized lab repo, fault
#   files, prompt injection), runner jobs instead of a local port, per-scenario TTL (ADR-0005),
#   inject/restore as a recoverable saga with an outbox job (ADR-0016, same pattern as ADR-0013).
"""Fault Lab experiments (PRD §7.1, FR-10.7) — FaultInjector port implementation.

Rules: LAB_ENABLED and a lab target are required; one live experiment per
target; TTL bounded per scenario; the original state is snapshotted before any
change; restores are idempotent; an independent deadline sweep (worker) restores
expired experiments; a failed restore is ``restore_failed`` with manual steps.

Saga (ADR-0016). Request transactions touch the database only: they record the
intent and queue a worker step (outbox). The worker runs one step per
transaction::

    requested ──fault commit──▶ fault_committed ──dispatch──▶ preparing ──runner──▶ running
    (any live state) ──restore──▶ restore_requested ──restore commit──▶ restore_committed
        ──dispatch──▶ restoring ──runner──▶ restored | restore_failed

Git steps are idempotent: commits carry ``GhostTrace-Lab-Experiment`` and
``GhostTrace-Lab-Step`` trailers, so a step that crashed after its git commit
adopts that commit instead of repeating it. Anything unexpected in the lab
repository stops the saga in ``needs_attention``; it never overwrites commits it
did not make. Runner result hooks only write the database.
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
from ghosttrace.db.models import Job, LabApply, LabExperiment, Target
from ghosttrace.domain.ports import RunnerJobSpec
from ghosttrace.jobs import queue
from ghosttrace.lab.repository import GitError, LabRepo, commit_message, init_lab_repo
from ghosttrace.reproduction.scenarios import FaultScenario, fault_patch_text, load_scenarios
from ghosttrace.runner.attestation import is_attested
from ghosttrace.runner.dispatch import RunnerDispatcher, on_result
from ghosttrace.runner.protocol import RunnerResult

# Worker-owned steps (the next transition is a saga step, not a runner result).
STEPS = ("requested", "fault_committed", "restore_requested", "restore_committed")
# Every non-terminal state: blocks a new experiment on the same target.
LIVE = (*STEPS, "preparing", "running", "restoring", "restore_failed", "needs_attention")
# States the TTL watchdog restores (restore states are already on their way).
EXPIRABLE = ("requested", "fault_committed", "preparing", "running")
GIT_KINDS = ("code_patch", "config_patch")
APPLY_IN_FLIGHT = ("requested", "committed", "dispatched", "rollback_pending")
STEP_JOB_KIND = "lab.experiment.advance"
MAX_STEP_ATTEMPTS = 5
TRAILER_EXPERIMENT = "GhostTrace-Lab-Experiment"
TRAILER_STEP = "GhostTrace-Lab-Step"
SYSTEM_ACTOR = "ghosttrace:fault-lab"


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


def _kind(experiment: LabExperiment) -> str:
    scenario = load_scenarios().get(experiment.scenario_id)
    return str(experiment.baseline_state.get("kind", scenario.kind if scenario else "fault_file"))


def _patch_files(patch: str) -> set[str]:
    return {line[6:].strip() for line in patch.splitlines() if line.startswith("+++ b/")}


# ---------------------------------------------------------------- bookkeeping


async def _set(session: AsyncSession, experiment: LabExperiment, status: str, *, actor_id: str, action: str,
               details: dict[str, Any] | None = None, decision: str | None = None) -> None:
    previous = experiment.status
    experiment.status = status
    experiment.step_attempts = 0  # the retry budget counts attempts at the current step only
    entry = {"from": previous, "to": status, "at": datetime.now(UTC).isoformat(), "actor": actor_id,
             **({"details": details} if details else {})}
    experiment.history = [*(experiment.history or []), entry]  # new list: JSON columns track reassignment only
    await session.flush()
    await chain.append(session, actor_id=actor_id, action=action, entity_type="lab_experiment",
                       entity_id=experiment.id, decision=decision or status,
                       details={"from": previous, "scenario": experiment.scenario_id, **(details or {})})


async def _lock(session: AsyncSession, experiment_id: uuid.UUID) -> LabExperiment:
    experiment = (await session.execute(select(LabExperiment).where(LabExperiment.id == experiment_id).with_for_update()
                                        .execution_options(populate_existing=True))).scalar_one_or_none()
    if experiment is None:
        raise LabError("not_found", "experiment not found", 404)
    return experiment


async def schedule_step(session: AsyncSession, experiment: LabExperiment, *, owner_id: str) -> Job:
    """Outbox: queue the next worker step in the caller's transaction."""

    target = await session.get(Target, experiment.target_id)
    assert target is not None
    experiment.step_attempts += 1
    experiment.steps_scheduled += 1
    job, _ = await queue.enqueue(
        session, kind=STEP_JOB_KIND, executor="worker", owner_id=owner_id, project_id=target.project_id,
        payload={"experiment_id": str(experiment.id)},
        idempotency_key=f"lab-experiment:{experiment.id}:{experiment.steps_scheduled}",
        timeout_seconds=300, max_attempts=3)
    experiment.step_job_id = job.id
    await session.flush()
    return job


async def _attention(session: AsyncSession, experiment: LabExperiment, reason: str, **details: Any) -> None:
    experiment.attention_from = experiment.status
    experiment.failure_reason = reason
    await _set(session, experiment, "needs_attention", actor_id=SYSTEM_ACTOR, action="lab.needs_attention",
               details={"reason": reason, **details})


async def _fail(session: AsyncSession, experiment: LabExperiment, code: str, message: str, **details: Any) -> None:
    """Nothing of this experiment is in git: the experiment ends without a restore."""

    experiment.failure_reason = f"{code}: {message}"
    experiment.ended_at = datetime.now(UTC)
    await _set(session, experiment, "failed", actor_id=SYSTEM_ACTOR, action="lab.inject_failed",
               details={"code": code, **details})


def _own_commits(repo: LabRepo, experiment: LabExperiment, step: str) -> list[str]:
    return [sha for sha in repo.commits_with_trailer(TRAILER_EXPERIMENT, str(experiment.id))
            if repo.trailers(sha).get(TRAILER_STEP) == step]


def _message(experiment: LabExperiment, subject: str, step: str) -> str:
    return commit_message(subject, {TRAILER_EXPERIMENT: str(experiment.id), TRAILER_STEP: step})


# ---------------------------------------------------------------- request (database only)


async def start_experiment(session: AsyncSession, target: Target, scenario_id: str, *, actor_id: str, project_id: str,
                           ttl_seconds: int | None = None, idempotency_key: str | None = None) -> LabExperiment:
    """Record the intent and its first step. Reads the lab repository; never writes it."""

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
    # Serialise starts per target: the live check below must not race another request.
    await session.execute(select(Target.id).where(Target.id == target.id).with_for_update())
    live = (await session.execute(select(LabExperiment).where(LabExperiment.target_id == target.id,
                                                              LabExperiment.status.in_(LIVE)))).scalars().first()
    if live is not None:
        raise LabError("experiment_running", f"experiment {live.id} is still {live.status}; restore it first")
    applying = (await session.execute(select(LabApply.id).where(LabApply.target_id == target.id,
                                                                LabApply.status.in_(APPLY_IN_FLIGHT)))).first()
    if applying is not None:
        raise LabError("lab_apply_in_progress", f"apply-to-lab {applying[0]} is in progress on this target")
    ttl = min(int(ttl_seconds or scenario.ttl_seconds), max_ttl(scenario))
    baseline: dict[str, Any] = {"scenario": scenario_id, "kind": scenario.kind, "service": scenario.service}
    if scenario.is_code_fault:
        repo = _repo(target)
        try:
            baseline["baseline_commit"] = repo.head()
            repo.check_patch(fault_patch_text(scenario))  # read-only: fail fast, nothing is written
        except GitError as exc:
            raise LabError("fault_patch_failed", f"fault patch does not apply to the lab repository: {exc}") from exc
    now = datetime.now(UTC)
    experiment = LabExperiment(target_id=target.id, scenario_id=scenario_id, target_ref={"label": "ghosttrace.lab=true",
                               "service": scenario.service}, baseline_state=baseline, ttl_seconds=ttl,
                               deadline=now + timedelta(seconds=ttl), status="requested", execution_mode="real",
                               created_by=actor_id, inject_result={},
                               history=[{"to": "requested", "at": now.isoformat(), "actor": actor_id}])
    session.add(experiment)
    await session.flush()
    job = await schedule_step(session, experiment, owner_id=actor_id)
    await chain.append(session, actor_id=actor_id, action="lab.inject_requested", entity_type="lab_experiment",
                       entity_id=experiment.id, details={"scenario": scenario_id, "ttl_seconds": ttl,
                                                         "deadline": experiment.deadline.isoformat(),
                                                         "baseline_commit": baseline.get("baseline_commit"),
                                                         "step_job_id": str(job.id),
                                                         "request_key": idempotency_key})
    return experiment


async def restore_experiment(session: AsyncSession, experiment: LabExperiment, *, actor_id: str, project_id: str,
                             reason: str = "manual restore") -> LabExperiment:
    """Request a restore (database only). Idempotent; also re-drives restore_failed and needs_attention."""

    experiment = await _lock(session, experiment.id)
    if experiment.status in ("restored", "cancelled"):
        return experiment
    if experiment.status in ("restore_requested", "restore_committed"):
        return experiment  # the saga owns it; reconcile re-queues a lost step
    if experiment.status == "restoring" and experiment.restore_job_id:
        job = await session.get(Job, experiment.restore_job_id)
        if job is not None and not queue.is_terminal(job):
            return experiment
    if experiment.status == "failed" and not experiment.inject_result.get("faulty_commit") and not experiment.inject_job_id:
        return experiment  # nothing was changed anywhere
    experiment.restore_reason = reason[:200]
    experiment.restore_requested_by = actor_id
    experiment.attention_from = None
    await _set(session, experiment, "restore_requested", actor_id=actor_id, action="lab.restore_requested",
               details={"reason": reason})
    await schedule_step(session, experiment, owner_id=actor_id)
    return experiment


async def enforce_deadlines(session: AsyncSession) -> int:
    """Independent watchdog sweep: restore every live experiment past its deadline (database only)."""

    now = datetime.now(UTC)
    query = select(LabExperiment).where(LabExperiment.status.in_(EXPIRABLE), LabExperiment.deadline <= now)
    if session.get_bind().dialect.name == "postgresql":
        query = query.with_for_update(skip_locked=True)
    rows = (await session.execute(query)).scalars().all()
    for experiment in rows:
        target = await session.get(Target, experiment.target_id)
        await restore_experiment(session, experiment, actor_id="ghosttrace:watchdog",
                                 project_id=target.project_id if target else "", reason="TTL expired")
    return len(rows)


# ---------------------------------------------------------------- worker steps


async def _fault_commit_step(session: AsyncSession, experiment: LabExperiment) -> None:
    if _kind(experiment) not in GIT_KINDS:
        await _set(session, experiment, "fault_committed", actor_id=SYSTEM_ACTOR, action="lab.fault_committed",
                   details={"git": "not used by this fault kind"})
        return
    scenario = load_scenarios().get(experiment.scenario_id)
    target = await session.get(Target, experiment.target_id)
    assert scenario is not None and target is not None
    repo = _repo(target)
    baseline = str(experiment.baseline_state["baseline_commit"])
    patch = fault_patch_text(scenario)
    head = repo.head()
    if head == baseline:
        dirty = repo.dirty_paths()
        if dirty and not dirty <= _patch_files(patch):
            await _attention(session, experiment, "the lab repository has uncommitted changes outside the fault patch",
                             paths=sorted(dirty)[:20])
            return
        if dirty:  # leftovers of this step's own interrupted `git apply --index`
            repo.reset_to_head()
        try:
            repo.check_patch(patch)
        except GitError as exc:
            await _fail(session, experiment, "fault_patch_failed", f"fault patch does not apply: {exc}")
            return
        sha = repo.commit_patch(patch, _message(experiment, f"lab fault {experiment.scenario_id}", "fault"))
        experiment.inject_result = {**experiment.inject_result, "faulty_commit": sha}
        await _set(session, experiment, "fault_committed", actor_id=SYSTEM_ACTOR, action="lab.fault_committed",
                   details={"faulty_commit": sha, "reset_interrupted_apply": bool(dirty)})
        return
    own = _own_commits(repo, experiment, "fault")
    if own and own[0] == head and repo.parents(head) == [baseline]:
        experiment.inject_result = {**experiment.inject_result, "faulty_commit": head}
        await _set(session, experiment, "fault_committed", actor_id=SYSTEM_ACTOR, action="lab.fault_committed",
                   details={"faulty_commit": head, "adopted": True})
        return
    if own:
        await _attention(session, experiment, "the lab repository moved past this experiment's fault commit",
                         lab_head=head, fault_commits=own[:5])
        return
    await _fail(session, experiment, "baseline_changed", "the lab repository changed before the fault was committed",
                lab_head=head, baseline_commit=baseline)


async def _inject_dispatch_step(session: AsyncSession, experiment: LabExperiment) -> None:
    scenario = load_scenarios().get(experiment.scenario_id)
    target = await session.get(Target, experiment.target_id)
    assert target is not None
    kind = _kind(experiment)
    params: dict[str, Any] = {"experiment_id": str(experiment.id), "scenario_id": experiment.scenario_id,
                              "service": experiment.baseline_state.get("service", "order-api"),
                              "ttl_seconds": experiment.ttl_seconds, "kind": kind,
                              "lab_commit": experiment.inject_result.get("faulty_commit")}
    if scenario is not None and kind == "fault_file":
        params["fault_file"] = dict(scenario.extra.get("fault_file") or {})
    if scenario is not None and kind == "prompt_injection":
        params["note"] = {"order_id": scenario.extra.get("note_order_id"), "text": scenario.extra.get("note_text")}
    experiment.inject_job_id = await RunnerDispatcher(session).submit(
        RunnerJobSpec(kind="lab.inject_fault", target_id=str(target.id), timeout_seconds=900, params=params),
        owner_id=experiment.created_by, project_id=target.project_id, idempotency_key=f"inject:{experiment.id}")
    await _set(session, experiment, "preparing", actor_id=SYSTEM_ACTOR, action="lab.inject_dispatched",
               details={"runner_job_id": str(experiment.inject_job_id), "lab_commit": params["lab_commit"]})


async def _restore_commit_step(session: AsyncSession, experiment: LabExperiment) -> None:
    if _kind(experiment) not in GIT_KINDS:
        await _set(session, experiment, "restore_committed", actor_id=SYSTEM_ACTOR, action="lab.restore_committed",
                   details={"git": "not used by this fault kind"})
        return
    target = await session.get(Target, experiment.target_id)
    assert target is not None
    repo = _repo(target)
    baseline = str(experiment.baseline_state["baseline_commit"])
    faulty = experiment.inject_result.get("faulty_commit")
    if not faulty:
        own_fault = _own_commits(repo, experiment, "fault")
        if not own_fault:
            await _set(session, experiment, "restore_committed", actor_id=SYSTEM_ACTOR, action="lab.restore_committed",
                       details={"git": "the fault was never committed"})
            return
        faulty = own_fault[0]  # the fault step crashed after its commit; adopt it
        experiment.inject_result = {**experiment.inject_result, "faulty_commit": faulty}
    head = repo.head()
    own_restore = _own_commits(repo, experiment, "restore")
    baseline_tree = repo.tree(baseline)
    # HEAD may be a later commit whose tree is exactly the fault tree, e.g. the rollback of a failed
    # apply-to-lab (found on the lab host, RL-13): restoring discards nothing anyone else made.
    if head == faulty or repo.tree(head) == repo.tree(faulty):
        dirty = repo.dirty_paths()
        # Leftovers in the fault's own files (an interrupted read-tree) are discarded by restore_tree.
        if dirty and not dirty <= repo.changed_files(baseline, faulty):
            await _attention(session, experiment, "the lab repository has uncommitted changes outside the fault",
                             paths=sorted(dirty)[:20])
            return
        sha = repo.restore_tree(baseline, _message(
            experiment, f"lab restore {experiment.scenario_id} ({experiment.restore_reason or 'restore'})", "restore"))
        experiment.restore_commit = sha
        await _set(session, experiment, "restore_committed", actor_id=SYSTEM_ACTOR, action="lab.restore_committed",
                   details={"restore_commit": sha, "faulty_commit": faulty,
                            **({"lab_head": head} if head != faulty else {})})
        return
    if own_restore and own_restore[0] == head and repo.tree(head) == baseline_tree:
        experiment.restore_commit = head
        await _set(session, experiment, "restore_committed", actor_id=SYSTEM_ACTOR, action="lab.restore_committed",
                   details={"restore_commit": head, "adopted": True})
        return
    if repo.tree(head) == baseline_tree and not repo.dirty_paths():
        # e.g. an applied fix already brought the tree back to the baseline: nothing to commit.
        await _set(session, experiment, "restore_committed", actor_id=SYSTEM_ACTOR, action="lab.restore_committed",
                   details={"git": "lab tree already equals the baseline", "lab_head": head})
        return
    await _attention(session, experiment, "the lab repository moved past the fault commit; restoring the baseline "
                     "tree would discard commits this experiment did not make", lab_head=head, faulty_commit=faulty)


async def _restore_dispatch_step(session: AsyncSession, experiment: LabExperiment) -> None:
    target = await session.get(Target, experiment.target_id)
    assert target is not None
    kind = _kind(experiment)
    lab_commit = (experiment.restore_commit or _repo(target).head()) if kind in GIT_KINDS else None
    experiment.restore_job_id = await RunnerDispatcher(session).submit(
        RunnerJobSpec(kind="lab.restore_fault", target_id=str(target.id), timeout_seconds=900, params={
            "experiment_id": str(experiment.id), "scenario_id": experiment.scenario_id,
            "service": experiment.baseline_state.get("service", "order-api"), "kind": kind, "lab_commit": lab_commit,
            "baseline_state": {k: v for k, v in experiment.baseline_state.items() if isinstance(v, str | int)}}),
        owner_id=experiment.restore_requested_by or SYSTEM_ACTOR, project_id=target.project_id,
        idempotency_key=f"restore:{experiment.id}:{experiment.steps_scheduled}")
    await _set(session, experiment, "restoring", actor_id=SYSTEM_ACTOR, action="lab.restore_dispatched",
               details={"runner_job_id": str(experiment.restore_job_id), "lab_commit": lab_commit,
                        "reason": experiment.restore_reason})


async def advance_once(session: AsyncSession, experiment_id: uuid.UUID) -> str:
    """Run the step for the current status under a row lock. The caller commits."""

    experiment = await _lock(session, experiment_id)
    if experiment.status == "requested":
        await _fault_commit_step(session, experiment)
    elif experiment.status == "fault_committed":
        await _inject_dispatch_step(session, experiment)
    elif experiment.status == "restore_requested":
        await _restore_commit_step(session, experiment)
    elif experiment.status == "restore_committed":
        await _restore_dispatch_step(session, experiment)
    return experiment.status


async def run_step_job(session: AsyncSession, job: Job) -> dict[str, Any]:
    """Worker handler: advance until the saga waits for the runner or ends; commit after each step."""

    experiment_id = uuid.UUID(job.payload["experiment_id"])
    steps: list[str] = []
    for _ in range(len(STEPS) + 1):
        status = await advance_once(session, experiment_id)
        await session.commit()
        steps.append(status)
        if status not in STEPS:
            break
    return {"experiment_id": str(experiment_id), "status": steps[-1], "steps": steps}


async def reconcile(session: AsyncSession) -> int:
    """Re-queue steps whose step job is gone or finished; give up after MAX_STEP_ATTEMPTS."""

    query = (select(LabExperiment).where(LabExperiment.status.in_(STEPS))
             .order_by(LabExperiment.created_at.asc()).limit(50))
    if session.get_bind().dialect.name == "postgresql":
        query = query.with_for_update(skip_locked=True)
    kicked = 0
    for experiment in (await session.execute(query)).scalars().all():
        job = await session.get(Job, experiment.step_job_id) if experiment.step_job_id else None
        if job is not None and not queue.is_terminal(job):
            continue
        if experiment.step_attempts >= MAX_STEP_ATTEMPTS:
            await _attention(session, experiment, "step attempts exhausted",
                             last_step_error=(job.error if job is not None else None))
            continue
        await schedule_step(session, experiment, owner_id="ghosttrace:reconcile")
        await chain.append(session, actor_id="ghosttrace:reconcile", action="lab.step_requeued",
                           entity_type="lab_experiment", entity_id=experiment.id, decision=experiment.status,
                           details={"attempt": experiment.step_attempts,
                                    "previous_job_status": job.status if job is not None else None})
        kicked += 1
    return kicked


# ---------------------------------------------------------------- runner results (database only)


def _failure(error: dict[str, Any] | None, result: RunnerResult | None, default: str) -> str:
    """``code`` of the runner error, with the failed lab check when there is one (e.g. lab_check_failed: fault_active)."""

    err = error or (result.error if result is not None else None) or {}
    code = str(err.get("code", default))
    return f"{code}: {err['check']}" if err.get("check") else code


@on_result("lab.inject_fault")
async def inject_result(session: AsyncSession, job: Job, result: RunnerResult | None, error: dict[str, Any] | None) -> None:
    experiment = await _lock(session, uuid.UUID(job.payload["experiment_id"]))
    if experiment.inject_job_id != job.id:
        return  # not this experiment's current inject job
    if experiment.status != "preparing":
        # Late delivery after a restore was requested: keep the facts, never move the saga back.
        experiment.inject_result = {**experiment.inject_result, "late_result": result.status if result else "failed"}
        return
    if result is not None and result.status == "succeeded":
        experiment.execution_mode = result.execution_mode
        experiment.inject_result = {**experiment.inject_result, **dict(result.lab), "execution_mode": result.execution_mode,
                                    "attested": is_attested(job)}  # ADR-0015
        await _set(session, experiment, "running", actor_id="ghosttrace:runner", action="lab.injected",
                   details=dict(result.lab), decision=result.execution_mode)
        return
    experiment.failure_reason = _failure(error, result, "inject failed")
    if result is not None and result.lab:
        experiment.inject_result = {**experiment.inject_result, **dict(result.lab), "execution_mode": result.execution_mode,
                                    "attested": is_attested(job)}  # the failed checks are evidence too
    await _set(session, experiment, "failed", actor_id="ghosttrace:runner", action="lab.inject_failed",
               details={"code": experiment.failure_reason})
    # Undo whatever the injection changed, as a saga step (git and runner), never inside this hook.
    await restore_experiment(session, experiment, actor_id="ghosttrace:runner", project_id=job.project_id,
                             reason="injection failed")


@on_result("lab.restore_fault")
async def restore_result(session: AsyncSession, job: Job, result: RunnerResult | None, error: dict[str, Any] | None) -> None:
    experiment = await _lock(session, uuid.UUID(job.payload["experiment_id"]))
    if experiment.restore_job_id != job.id or experiment.status != "restoring":
        return  # duplicate or late delivery; the saga already moved on
    experiment.ended_at = datetime.now(UTC)
    if result is not None and result.status == "succeeded" and result.lab.get("restore_verified"):
        experiment.restore_evidence = {**dict(result.lab), "execution_mode": result.execution_mode,
                                       "attested": is_attested(job)}  # ADR-0015
        await _set(session, experiment, "restored", actor_id="ghosttrace:runner", action="lab.restored",
                   decision=result.execution_mode)
        return
    experiment.failure_reason = _failure(error, result, "restore not verified")
    experiment.restore_evidence = {
        "checks": list((result.lab if result is not None else {}).get("checks") or []),
        "execution_mode": result.execution_mode if result is not None else None,
        "attested": is_attested(job),
        "manual_steps": [
            "python examples/customer-support-agent/faults/<scenario>/restore.py --lab-repo <LAB_REPO_PATH> --baseline <baseline_commit>",
            "docker compose -p ghosttrace-lab -f deploy/lab-host/compose.lab.yaml up -d --build --no-deps <service>",
            "remove /var/lib/support-lab/fault.json from the labelled container if present; reseed notes",
        ],
        "baseline_state": experiment.baseline_state,
    }
    await _set(session, experiment, "restore_failed", actor_id="ghosttrace:runner", action="lab.restore_failed")
