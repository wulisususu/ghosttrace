# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Apply-to-lab saga (ADR-0013, review finding P1-03).

A git repository cannot take part in a database transaction, so applying an
approved patch is a saga recorded in ``lab_applies``:

``requested`` (approval consumed, outbox job queued — one DB transaction, no git)
→ ``committed`` (patch committed to the lab repository with trailers)
→ ``dispatched`` (runner job ``lab.apply_patch`` queued)
→ ``deployed`` → ``health_verified`` → ``business_recovered`` (ADR-0014: the runner's
attested acceptance stages; only the last one marks the patch ``applied_to_lab``)
| ``simulated`` | ``rollback_pending`` → ``rolled_back``;
plus ``aborted`` (nothing of this apply in git) and ``needs_attention``.

A failed acceptance stage keeps its evidence in ``acceptance`` (stage reports,
the runner's automatic redeploy of the baseline, attested artifact ids) and
rolls the lab repository back. A real result without a verified signed
manifest (ADR-0015) never counts as acceptance.

Each external step runs in the worker under a row lock and commits on its own.
Steps inspect git before acting, so a step repeated after a crash adopts its
own earlier commit instead of committing twice, and refuses to touch lab
history it does not recognise. A reconciliation sweep re-queues steps whose
job died.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ghosttrace.audit import chain
from ghosttrace.config import get_settings
from ghosttrace.db.models import (
    Approval,
    Incident,
    Job,
    LabApply,
    PatchCandidate,
    Target,
    VerificationRun,
)
from ghosttrace.domain.ports import RunnerJobSpec
from ghosttrace.jobs import queue
from ghosttrace.lab.repository import GitError, LabRepo, commit_message
from ghosttrace.repair import recovery_probes
from ghosttrace.runner.attestation import is_attested
from ghosttrace.runner.dispatch import RunnerDispatcher, on_result
from ghosttrace.runner.protocol import RunnerResult, StageReport
from ghosttrace.security.policy import PolicySet

STEP_JOB_KIND = "lab.apply.advance"
ACTIVE = ("requested", "committed", "rollback_pending")
MAX_STEP_ATTEMPTS = 5
TRAILER_APPLY = "GhostTrace-Lab-Apply"
TRAILER_DIGEST = "GhostTrace-Patch-Digest"
TRAILER_ROLLBACK = "GhostTrace-Lab-Rollback"
SYSTEM_ACTOR = "ghosttrace:lab-apply"


class LabApplyError(RuntimeError):
    def __init__(self, code: str, message: str, status: int = 409) -> None:
        super().__init__(message)
        self.code = code
        self.status = status


# ---------------------------------------------------------------- bookkeeping


async def _set(session: AsyncSession, apply: LabApply, status: str, *, actor_id: str, action: str,
               details: dict[str, Any] | None = None) -> None:
    previous = apply.status
    apply.status = status
    apply.row_version += 1
    apply.step_attempts = 0  # the retry budget counts attempts at the current step only
    entry = {"from": previous, "to": status, "at": datetime.now(UTC).isoformat(), "actor": actor_id,
             **({"details": details} if details else {})}
    apply.history = [*(apply.history or []), entry]  # new list: JSON columns track reassignment only
    await session.flush()
    await chain.append(session, actor_id=actor_id, action=action, entity_type="lab_apply", entity_id=apply.id,
                       decision=status, details={"from": previous, "patch_id": str(apply.patch_id),
                                                 "approval_id": str(apply.approval_id), **(details or {})})


async def _lock(session: AsyncSession, apply_id: uuid.UUID) -> LabApply:
    apply = (await session.execute(select(LabApply).where(LabApply.id == apply_id).with_for_update()
                                   .execution_options(populate_existing=True))).scalar_one_or_none()
    if apply is None:
        raise LabApplyError("not_found", "lab apply not found", 404)
    return apply


async def schedule_step(session: AsyncSession, apply: LabApply, *, owner_id: str) -> Job:
    """Outbox: queue the next worker step in the caller's transaction."""

    apply.step_attempts += 1
    apply.steps_scheduled += 1
    job, _ = await queue.enqueue(
        session, kind=STEP_JOB_KIND, executor="worker", owner_id=owner_id, project_id=apply.project_id,
        payload={"apply_id": str(apply.id)}, idempotency_key=f"lab-apply:{apply.id}:{apply.steps_scheduled}",
        timeout_seconds=300, max_attempts=3)
    apply.step_job_id = job.id
    await session.flush()
    return job


async def start(session: AsyncSession, *, patch: PatchCandidate, approval: Approval, target: Target,
                actor_id: str, project_id: str) -> tuple[LabApply, Job]:
    """Record the intent and its first step. Touches the database only."""

    apply = LabApply(patch_id=patch.id, approval_id=approval.id, target_id=target.id, project_id=project_id,
                     actor_id=actor_id, baseline_sha=approval.baseline_sha, patch_digest=patch.diff_digest,
                     status="requested", history=[{"to": "requested", "at": datetime.now(UTC).isoformat(),
                                                   "actor": actor_id}])
    session.add(apply)
    await session.flush()
    job = await schedule_step(session, apply, owner_id=actor_id)
    await chain.append(session, actor_id=actor_id, action="patch.apply_requested", entity_type="patch", entity_id=patch.id,
                       details={"approval_id": str(approval.id), "apply_id": str(apply.id), "step_job_id": str(job.id),
                                "baseline_sha": approval.baseline_sha})
    return apply, job


# ---------------------------------------------------------------- git inspection


def _repo(target: Target) -> LabRepo:
    if not target.lab_repo_path:
        raise LabApplyError("lab_only", "target has no lab repository", 403)
    return LabRepo(Path(target.lab_repo_path))


def _is_own_apply_commit(repo: LabRepo, sha: str, apply: LabApply, patch: PatchCandidate) -> bool:
    trailers = repo.trailers(sha)
    return (trailers.get(TRAILER_APPLY) == str(apply.id) and trailers.get(TRAILER_DIGEST) == apply.patch_digest
            and repo.parents(sha) == [apply.baseline_sha]
            and repo.changed_files(apply.baseline_sha, sha) == set(patch.files))


def _own_commits_in_history(repo: LabRepo, key: str, apply: LabApply) -> list[str]:
    return repo.commits_with_trailer(key, str(apply.id))


async def _context(session: AsyncSession, apply: LabApply) -> tuple[PatchCandidate, Target, LabRepo]:
    patch = await session.get(PatchCandidate, apply.patch_id)
    target = await session.get(Target, apply.target_id)
    if patch is None or target is None:
        raise LabApplyError("not_found", "patch or target of this lab apply no longer exists", 404)
    return patch, target, _repo(target)


# ---------------------------------------------------------------- terminal helpers


async def _attention(session: AsyncSession, apply: LabApply, reason: str, **details: Any) -> None:
    apply.attention_from = apply.status
    apply.last_error = {"code": "needs_attention", "reason": reason, **details}
    await _set(session, apply, "needs_attention", actor_id=SYSTEM_ACTOR, action="lab_apply.needs_attention",
               details={"reason": reason, **details})


async def _abort(session: AsyncSession, apply: LabApply, patch: PatchCandidate, code: str, message: str,
                 **details: Any) -> None:
    """Nothing of this apply is in git: give the approval and the patch back, like an expiry."""

    approval = await session.get(Approval, apply.approval_id)
    if approval is not None and approval.status in ("consumed", "active"):
        approval.status = "revoked"
        await chain.append(session, actor_id=SYSTEM_ACTOR, action="approval.revoked", entity_type="approval",
                           entity_id=approval.id, decision="revoked", details={"reason": code, "apply_id": str(apply.id)})
    if patch.status == "approved_for_lab":
        patch.status, patch.row_version = "proposed", patch.row_version + 1
    apply.last_error = {"code": code, "message": message[:500], **details}
    await _set(session, apply, "aborted", actor_id=SYSTEM_ACTOR, action="lab_apply.aborted",
               details={"code": code, **details})


# ---------------------------------------------------------------- steps


async def _commit_step(session: AsyncSession, apply: LabApply) -> None:
    patch, _target, repo = await _context(session, apply)
    head = repo.head()
    if head == apply.baseline_sha:
        dirty = repo.dirty_paths()
        if dirty and not dirty <= set(patch.files):
            await _attention(session, apply, "the lab repository has uncommitted changes outside the patch",
                             paths=sorted(dirty)[:20])
            return
        if dirty:  # leftovers of this apply's own interrupted `git apply --index`
            repo.reset_to_head()
        try:
            repo.check_patch(patch.diff_text)
        except GitError as exc:
            await _abort(session, apply, patch, "apply_conflict", f"patch no longer applies: {exc}")
            return
        sha = repo.commit_patch(patch.diff_text, commit_message(
            f"apply patch {patch.id} v{patch.version} (approval {apply.approval_id})",
            {TRAILER_APPLY: str(apply.id), TRAILER_DIGEST: apply.patch_digest}))
        apply.applied_commit = sha
        await _set(session, apply, "committed", actor_id=SYSTEM_ACTOR, action="lab_apply.committed",
                   details={"applied_commit": sha, "reset_interrupted_apply": bool(dirty)})
        return
    if _is_own_apply_commit(repo, head, apply, patch):
        apply.applied_commit = head
        await _set(session, apply, "committed", actor_id=SYSTEM_ACTOR, action="lab_apply.committed",
                   details={"applied_commit": head, "adopted": True})
        return
    own = _own_commits_in_history(repo, TRAILER_APPLY, apply)
    if own:
        await _attention(session, apply, "the lab repository moved past this apply's commit",
                         lab_head=head, apply_commits=own[:5])
        return
    await _abort(session, apply, patch, "baseline_changed", "the lab baseline changed before the patch was committed",
                 lab_head=head, approved_baseline=apply.baseline_sha)


def _service_for(patch: PatchCandidate) -> str:
    mcp = any(f.startswith("src/support_target/order_mcp/") or f == "deploy/lab.env" for f in patch.files)
    return "order-mcp" if mcp else "order-api"


async def _acceptance_spec(session: AsyncSession, apply: LabApply, target: Target) -> dict[str, Any] | None:
    """The business bar for the live lab: the tests and failing request of the approved verification."""

    approval = await session.get(Approval, apply.approval_id)
    run = await session.get(VerificationRun, approval.verification_id) if approval and approval.verification_id else None
    vjob = await session.get(Job, run.job_id) if run is not None and run.job_id else None
    if run is None or vjob is None or not (vjob.payload or {}).get("tests"):
        return None
    knobs = dict((target.repair_scope or {}).get("lab_acceptance") or {})
    patch = await session.get(PatchCandidate, apply.patch_id)
    incident = await session.get(Incident, patch.incident_id) if patch is not None else None
    return {"tests": vjob.payload["tests"], "manifest": vjob.payload.get("manifest"),
            "health_timeout_seconds": int(knobs.get("health_timeout_seconds", 120)),
            "stability_seconds": int(knobs.get("stability_seconds", 10)),
            "replay_runs": min(int(knobs.get("replay_runs", 3)), recovery_probes.MAX_RUNS_PER_TOOL),
            "recovery": await _recovery_spec(session, incident, target)}


async def _recovery_spec(session: AsyncSession, incident: Incident | None, target: Target) -> dict[str, Any]:
    """Every failed tool operation of the incident, and which of them the runner may replay
    (spec mcp-recovery-evidence). A policy that cannot be read replays nothing (fail closed)."""

    if incident is None:
        return {"calls": [], "unproven": [], "failed_on": {}}
    tools = await recovery_probes.failed_tools(session, incident)
    try:
        policy = PolicySet(get_settings().ghosttrace_policy_file)
    except (OSError, ValueError) as exc:
        return {"calls": [], "failed_on": {t: [s] for s, t in tools},
                "unproven": [{"tool": t, "service": s, "reason": f"tool policy unavailable: {type(exc).__name__}"}
                             for s, t in tools]}
    identity = str((target.repair_scope or {}).get("repro_identity") or "demo-ada")
    return recovery_probes.plan_recovery(policy, tools, identity=identity).as_spec()


async def _dispatch_step(session: AsyncSession, apply: LabApply) -> None:
    patch, target, _repo_ = await _context(session, apply)
    assert apply.applied_commit is not None
    acceptance = await _acceptance_spec(session, apply, target)
    if acceptance is None:
        await _attention(session, apply, "the approved verification (tests and failing request) is unavailable; "
                                         "the lab acceptance cannot be defined")
        return
    job_id = await RunnerDispatcher(session).submit(
        RunnerJobSpec(kind="lab.apply_patch", target_id=str(target.id),
                      timeout_seconds=1200 + 2 * int(acceptance["health_timeout_seconds"]), params={
            "patch_id": str(patch.id), "approval_id": str(apply.approval_id), "patch_digest": apply.patch_digest,
            "diff": patch.diff_text, "baseline_sha": apply.baseline_sha, "applied_commit": apply.applied_commit,
            "service": _service_for(patch), "acceptance": acceptance}),
        owner_id=apply.actor_id, project_id=apply.project_id, idempotency_key=f"apply:{apply.approval_id}")
    apply.runner_job_id = job_id
    approval = await session.get(Approval, apply.approval_id)
    if approval is not None:
        approval.consumed_by_job = job_id
    await _set(session, apply, "dispatched", actor_id=SYSTEM_ACTOR, action="patch.apply_dispatched",
               details={"runner_job_id": str(job_id), "applied_commit": apply.applied_commit})


async def _rollback_step(session: AsyncSession, apply: LabApply) -> None:
    patch, _target, repo = await _context(session, apply)
    head = repo.head()
    rollback: str | None
    if apply.applied_commit and head == apply.applied_commit:
        rollback = repo.restore_tree(apply.baseline_sha, commit_message(
            f"rollback failed apply of patch {patch.id}", {TRAILER_ROLLBACK: str(apply.id)}))
        adopted = False
    elif (repo.trailers(head).get(TRAILER_ROLLBACK) == str(apply.id)
          and repo.tree(head) == repo.tree(apply.baseline_sha)):
        rollback, adopted = head, True
    elif head == apply.baseline_sha:
        rollback, adopted = None, False  # the lab tree already is the baseline
    else:
        await _attention(session, apply, "the lab repository moved since the failed apply; not rolling back",
                         lab_head=head, applied_commit=apply.applied_commit)
        return
    apply.rollback_commit = rollback
    recovery = ((apply.acceptance or {}).get("report") or {}).get("recovery") or {}
    service_recovered = bool(recovery.get("ok"))
    if service_recovered:
        note = (f"lab repository restored to the approved baseline; the runner redeployed {apply.baseline_sha[:12]} "
                "and it passed the deploy and health stages")
    else:
        note = (f"lab repository restored to the approved baseline; the lab service was NOT shown to be recovered "
                f"({recovery.get('error') or 'no runner recovery report'}) — redeploy {apply.baseline_sha[:12]} "
                "(lab.restore_fault) and check its health")
    lab_apply = dict((patch.risk or {}).get("lab_apply") or {})
    patch.risk = {**patch.risk, "lab_apply": {**lab_apply, "rollback_commit": rollback, "service_recovered": service_recovered,
                                              "recovery": note}}
    await _set(session, apply, "rolled_back", actor_id=SYSTEM_ACTOR, action="lab_apply.rolled_back",
               details={"rollback_commit": rollback, "adopted": adopted, "service_recovered": service_recovered})
    if not service_recovered:
        await chain.append(session, actor_id=SYSTEM_ACTOR, action="lab_apply.service_not_recovered",
                           entity_type="lab_apply", entity_id=apply.id, decision="needs_redeploy",
                           details={"baseline_sha": apply.baseline_sha, "recovery": recovery or None})


async def advance_once(session: AsyncSession, apply_id: uuid.UUID) -> str:
    """Run the step for the current status under a row lock. The caller commits."""

    apply = await _lock(session, apply_id)
    if apply.status == "requested":
        await _commit_step(session, apply)
    elif apply.status == "committed":
        await _dispatch_step(session, apply)
    elif apply.status == "rollback_pending":
        await _rollback_step(session, apply)
    return apply.status


async def run_step_job(session: AsyncSession, job: Job) -> dict[str, Any]:
    """Worker handler: advance until the saga waits for the runner or ends; commit after each step."""

    apply_id = uuid.UUID(job.payload["apply_id"])
    steps: list[str] = []
    for _ in range(len(ACTIVE) + 1):
        status = await advance_once(session, apply_id)
        await session.commit()
        steps.append(status)
        if status not in ACTIVE:
            break
    return {"apply_id": str(apply_id), "status": steps[-1], "steps": steps}


# ---------------------------------------------------------------- runner result


@on_result("lab.apply_patch")
async def apply_result(session: AsyncSession, job: Job, result: RunnerResult | None, error: dict[str, Any] | None) -> None:
    """Runner outcome. Database only: a failed apply schedules the git rollback as a saga step."""

    apply = (await session.execute(select(LabApply).where(LabApply.runner_job_id == job.id).with_for_update()
                                   .execution_options(populate_existing=True))).scalar_one_or_none()
    if apply is None:
        await chain.append(session, actor_id="ghosttrace:runner", action="patch.apply_result_orphaned",
                           entity_type="job", entity_id=job.id, decision="ignored")
        return
    if apply.status != "dispatched":
        return  # duplicate or late delivery; the saga already moved on
    patch = await session.get(PatchCandidate, apply.patch_id)
    if patch is None:
        return
    ok = result is not None and result.status == "succeeded"
    real = result is not None and result.execution_mode == "real"
    attested = real and is_attested(job)
    report = result.acceptance if result is not None else None
    record = job.attestation or {}
    apply.acceptance = {
        "execution_mode": result.execution_mode if result is not None else None,
        "attested": attested,
        "attestation": {k: record.get(k) for k in ("status", "key_fingerprint", "manifest_digest", "artifact_ids")}
        if record else None,
        "report": report.model_dump(mode="json") if report is not None else None,
    }
    problems: list[str] = []
    if real:
        if not attested:
            problems.append("runner result is not attested by a provisioned node key (ADR-0015)")
        if report is None:
            problems.append("no acceptance report")
        elif report.commit != apply.applied_commit or report.service != _service_for(patch):
            problems.append("acceptance report is for a different commit or service")
    if ok and real and not problems and report is not None and report.failed_stage() is None:
        # ADR-0014: deployed → health_verified → business_recovered, each with its own evidence.
        for stage in report.stages:
            await _set(session, apply, stage.stage, actor_id="ghosttrace:runner", action=f"lab_apply.{stage.stage}",
                       details={"duration_ms": stage.duration_ms, **_stage_summary(stage)})
        patch.status = "applied_to_lab"
        await chain.append(session, actor_id="ghosttrace:runner", action="patch.applied_to_lab", entity_type="patch",
                           entity_id=patch.id, decision="applied",
                           details={"commit": apply.applied_commit, "apply_id": str(apply.id),
                                    "manifest_digest": record.get("manifest_digest")})
        return
    if ok and not real:
        # Simulated runner: the lab repository commit exists but no lab container changed.
        patch.risk = {**patch.risk, "lab_apply": {"execution_mode": "simulated", "commit": apply.applied_commit,
                                                  "note": "simulated runner; not applied to a running lab"}}
        await chain.append(session, actor_id="ghosttrace:runner", action="patch.apply_simulated", entity_type="patch",
                           entity_id=patch.id, decision="simulated")
        await _set(session, apply, "simulated", actor_id="ghosttrace:runner", action="lab_apply.simulated")
        return
    failure = error or (result.error if result else None)
    if report is None:
        failed_stage = "unknown"  # no stage report at all (runner error, lease expiry, cancellation)
    else:
        failed_stage = report.failed_stage() or "acceptance_unproven"
    if attested and report is not None and not problems:
        # Record how far the attested acceptance got before it failed (evidence, not success).
        for stage in report.stages:
            if not stage.ok:
                break
            await _set(session, apply, stage.stage, actor_id="ghosttrace:runner", action=f"lab_apply.{stage.stage}",
                       details={"duration_ms": stage.duration_ms, **_stage_summary(stage)})
    failed_report = next((s for s in (report.stages if report else []) if not s.ok), None)
    recovery = report.recovery if report is not None else None
    code = "acceptance_unproven" if ok and problems else "runner_failed"
    patch.status = "failed"
    patch.risk = {**patch.risk, "lab_apply": {
        "error": failure, "apply_id": str(apply.id), "rollback_commit": None, "failed_stage": failed_stage,
        "stage_error": failed_report.error if failed_report else None, "problems": problems,
        "evidence_artifact_ids": list(record.get("artifact_ids") or []) if attested else [],
        "service_recovered": bool(recovery and recovery.ok),
        "recovery": "rollback of the lab repository scheduled"}}
    await chain.append(session, actor_id="ghosttrace:runner", action="patch.apply_failed", entity_type="patch",
                       entity_id=patch.id, decision="failed",
                       details={"apply_id": str(apply.id), "failed_stage": failed_stage, "problems": problems[:5],
                                "service_recovered": bool(recovery and recovery.ok)})
    apply.last_error = {"code": code, "error": failure, "failed_stage": failed_stage, "problems": problems,
                        "stage_error": failed_report.error if failed_report else None,
                        "recovery_ok": bool(recovery and recovery.ok)}
    await _set(session, apply, "rollback_pending", actor_id="ghosttrace:runner", action="lab_apply.rollback_pending",
               details={"failed_stage": failed_stage})
    await schedule_step(session, apply, owner_id=SYSTEM_ACTOR)


def _stage_summary(stage: StageReport) -> dict[str, Any]:
    keep = ("commit", "container_id", "image_id", "built_image_id", "method", "docker_health", "http_status", "replays")
    out: dict[str, Any] = {k: stage.detail[k] for k in keep if k in stage.detail}
    if stage.tests:
        out["tests"] = [{"selection": t.selection, "exit_code": t.exit_code, "passed": t.passed, "failed": t.failed}
                        for t in stage.tests]
    if stage.runs:
        out["replay_statuses"] = [r.http_status for r in stage.runs]
    return out


# ---------------------------------------------------------------- reconciliation


async def reconcile(session: AsyncSession) -> int:
    """Re-queue steps of active sagas whose step job is gone or finished; give up after MAX_STEP_ATTEMPTS."""

    query = select(LabApply).where(LabApply.status.in_(ACTIVE)).order_by(LabApply.updated_at.asc()).limit(50)
    if session.get_bind().dialect.name == "postgresql":
        query = query.with_for_update(skip_locked=True)
    kicked = 0
    for apply in (await session.execute(query)).scalars().all():
        job = await session.get(Job, apply.step_job_id) if apply.step_job_id else None
        if job is not None and not queue.is_terminal(job):
            continue  # a step is queued or running
        if apply.step_attempts >= MAX_STEP_ATTEMPTS:
            await _attention(session, apply, "step attempts exhausted",
                             last_step_error=(job.error if job is not None else None))
            continue
        await schedule_step(session, apply, owner_id="ghosttrace:reconcile")
        await chain.append(session, actor_id="ghosttrace:reconcile", action="lab_apply.step_requeued",
                           entity_type="lab_apply", entity_id=apply.id, decision=apply.status,
                           details={"attempt": apply.step_attempts,
                                    "previous_job_status": job.status if job is not None else None})
        kicked += 1
    return kicked


def inspect_lab(apply: LabApply, target: Target | None) -> dict[str, Any]:
    """Compare the live lab HEAD with what the saga recorded (read-only)."""

    if target is None or not target.lab_repo_path:
        return {"lab_head": None, "consistent": None, "detail": "no lab repository"}
    repo = LabRepo(Path(target.lab_repo_path))
    try:
        head = repo.head()
        if apply.status == "requested":
            ok = head == apply.baseline_sha or bool(repo.commits_with_trailer(TRAILER_APPLY, str(apply.id)))
            detail = "waiting for the commit step"
        elif apply.status in ("committed", "dispatched", "deployed", "health_verified", "business_recovered",
                              "simulated", "rollback_pending"):
            ok = bool(apply.applied_commit) and repo.is_ancestor(str(apply.applied_commit), head)
            detail = "the apply commit is in the lab history" if ok else "the apply commit is not in the lab history"
        elif apply.status == "rolled_back":
            ok = repo.tree(head) == repo.tree(apply.baseline_sha)
            detail = "lab tree equals the baseline" if ok else "lab tree changed after the rollback"
        elif apply.status == "aborted":
            ok = not repo.commits_with_trailer(TRAILER_APPLY, str(apply.id))
            detail = "no commit of this apply exists" if ok else "a commit of this aborted apply exists"
        else:
            ok, detail = None, str((apply.last_error or {}).get("reason", "needs attention"))
    except GitError as exc:
        return {"lab_head": None, "consistent": None, "detail": f"lab repository unavailable: {exc}"}
    return {"lab_head": head, "consistent": ok, "detail": detail}


async def retry(session: AsyncSession, apply_id: uuid.UUID, *, actor_id: str) -> LabApply:
    """Re-drive an apply out of needs_attention after a human fixed the lab repository."""

    apply = await _lock(session, apply_id)
    if apply.status != "needs_attention":
        raise LabApplyError("invalid_state", f"lab apply is {apply.status}; only needs_attention can be re-driven")
    resume = apply.attention_from if apply.attention_from in ACTIVE else "requested"
    apply.attention_from = None
    await _set(session, apply, resume, actor_id=actor_id, action="lab_apply.retried")
    await schedule_step(session, apply, owner_id=actor_id)
    return apply
