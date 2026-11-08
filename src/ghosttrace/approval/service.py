# SPDX-License-Identifier: Apache-2.0
# Provenance: upstream-adapted
# Upstream: ai-aegis 1.0.3 aegis/app/database/repositories/jit_access.py (+ routes/jit_access.py)
# Copyright 2026 Aegis (derived from SecureVector AI Threat Monitor). Modifications Copyright (c)
#   2026 GhostTrace contributors.
# Changes: AI Aegis JIT semantics kept — grants always bounded (no unbounded duration), the
#   status-predicated UPDATE is the concurrency gate (exactly one caller flips state), rows are
#   never deleted (only status transitions), stale grants auto-expire. GhostTrace tightens the
#   scope to ONE patch digest + version + target + baseline SHA, consumed exactly once by one
#   apply-to-lab job, and requires a real verified verification and separation of duties.
#   Every patch rejection revokes the patch's active approvals in the same transaction, and
#   apply-to-lab re-reads the locked patch row and refuses unless it is still approved_for_lab.
"""ApprovalService (PRD FR-08, M12)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ghosttrace.audit import chain
from ghosttrace.db.models import Approval, Incident, Job, PatchCandidate, Target, VerificationRun
from ghosttrace.domain.ports import RunnerJobSpec
from ghosttrace.incidents import workflow
from ghosttrace.lab.repository import GitError, LabRepo
from ghosttrace.runner.dispatch import RunnerDispatcher, on_result
from ghosttrace.runner.protocol import RunnerResult

# AI Aegis JIT offers 15m / 1h; GhostTrace approvals are short-lived and single-use.
APPROVAL_TTL = {"15m": timedelta(minutes=15), "1h": timedelta(hours=1)}
MAX_ACTIVE_PER_TARGET = 5


class ApprovalError(PermissionError):
    def __init__(self, code: str, message: str, status: int = 409) -> None:
        super().__init__(message)
        self.code = code
        self.status = status


async def _latest_verification(session: AsyncSession, patch: PatchCandidate) -> VerificationRun | None:
    return (await session.execute(select(VerificationRun).where(VerificationRun.patch_id == patch.id)
                                  .order_by(VerificationRun.created_at.desc()).limit(1))).scalar_one_or_none()


async def _lock_patch(session: AsyncSession, patch_id: uuid.UUID) -> PatchCandidate:
    """Re-read the patch row under a row lock so reject and apply-to-lab serialise on it."""

    locked = (await session.execute(select(PatchCandidate).where(PatchCandidate.id == patch_id).with_for_update()
                                    .execution_options(populate_existing=True))).scalar_one_or_none()
    if locked is None:
        raise ApprovalError("not_found", "patch not found", 404)
    return locked


async def _revoke_active_approvals(session: AsyncSession, patch_id: uuid.UUID, *, actor_id: str,
                                   reason: str) -> list[uuid.UUID]:
    revoked = list((await session.execute(
        update(Approval).where(Approval.patch_id == patch_id, Approval.status == "active")
        .values(status="revoked").returning(Approval.id).execution_options(synchronize_session=False))).scalars())
    for approval_id in revoked:
        await chain.append(session, actor_id=actor_id, action="approval.revoked", entity_type="approval",
                           entity_id=approval_id, decision="revoked", details={"reason": reason})
    return revoked


async def reject_patch(session: AsyncSession, patch: PatchCandidate, *, actor_id: str, reason: str,
                       expected_version: int) -> PatchCandidate:
    """Reject a patch; its active approvals are revoked in the same transaction."""

    patch = await _lock_patch(session, patch.id)
    if patch.row_version != expected_version:
        raise ApprovalError("version_conflict", "patch was modified; reload and retry")
    if patch.status in ("applied_to_lab", "rejected", "superseded"):
        raise ApprovalError("invalid_state", f"patch is {patch.status}")
    if patch.status == "approved_for_lab":
        dispatched = (await session.execute(select(Approval.id).where(
            Approval.patch_id == patch.id, Approval.status == "consumed").limit(1))).scalar_one_or_none()
        if dispatched is not None:
            raise ApprovalError("apply_dispatched", "the patch was already committed to the lab repository under "
                                                    f"approval {dispatched}; restore the lab instead of rejecting")
    revoked = await _revoke_active_approvals(session, patch.id, actor_id=actor_id, reason="patch rejected")
    patch.status, patch.row_version = "rejected", patch.row_version + 1
    await chain.append(session, actor_id=actor_id, action="patch.rejected", entity_type="patch", entity_id=patch.id,
                       decision="rejected", details={"reason": reason, "revoked_approvals": [str(a) for a in revoked]})
    await session.flush()
    incident = await session.get(Incident, patch.incident_id)
    if incident is not None and incident.workflow_status in ("awaiting_approval", "verified"):
        await workflow.transition(session, incident, "patch_proposed", actor_id=actor_id,
                                  reason=f"patch v{patch.version} rejected: {reason[:200]}",
                                  basis={"patch_id": str(patch.id), "revoked_approvals": [str(a) for a in revoked]})
    return patch


async def decide(
    session: AsyncSession, patch: PatchCandidate, *, actor_id: str, roles: frozenset[str],
    decision: Literal["approved", "rejected"], comment: str | None, expected_patch_digest: str,
    expected_version: int, duration: Literal["15m", "1h"] = "15m",
) -> Approval:
    if "approver" not in roles and "admin" not in roles:
        raise ApprovalError("forbidden", "approver role required", 403)
    if actor_id.startswith(("ghosttrace:", "runner:", "agent:")):
        raise ApprovalError("forbidden", "automated actors cannot approve", 403)
    if patch.diff_digest != expected_patch_digest or patch.version != expected_version:
        raise ApprovalError("patch_changed", "the patch changed since it was reviewed; review the current version")
    if patch.status != "proposed":
        raise ApprovalError("invalid_patch_state", f"patch is {patch.status}")
    author = (patch.model_provenance or {}).get("author")
    if decision == "approved" and author and author == actor_id:
        raise ApprovalError("separation_of_duties", "the author of a patch cannot approve it", 403)
    verification = await _latest_verification(session, patch)
    if decision == "approved" and (verification is None or not verification.verified):
        state = "missing" if verification is None else f"{verification.result}/{verification.execution_mode}"
        raise ApprovalError("verification_required", f"approval requires a real verified verification (latest: {state})")
    target = await session.get(Target, patch.target_id)
    assert target is not None
    if target.environment != "lab":
        raise ApprovalError("lab_only", "approvals only authorise application to a lab target", 403)
    active = (await session.execute(select(Approval).where(Approval.target_id == target.id,
                                                           Approval.status == "active"))).scalars().all()
    if decision == "approved" and len(active) >= MAX_ACTIVE_PER_TARGET:
        raise ApprovalError("too_many_active", "too many active approvals for this target")
    now = datetime.now(UTC)
    approval = Approval(
        patch_id=patch.id, target_id=target.id, verification_id=verification.id if verification else None,
        actor_id=actor_id, decision=decision, scope="apply_to_lab", baseline_sha=patch.source_commit,
        patch_digest=patch.diff_digest, patch_version=patch.version, comment=(comment or "")[:2000] or None,
        expires_at=now + APPROVAL_TTL[duration], status="active" if decision == "approved" else "rejected",
    )
    session.add(approval)
    # CAS on the patch row: exactly one decision wins (AI Aegis status-predicated UPDATE gate).
    result = await session.execute(
        update(PatchCandidate).where(PatchCandidate.id == patch.id, PatchCandidate.row_version == patch.row_version,
                                     PatchCandidate.status == "proposed")
        .values(status="approved_for_lab" if decision == "approved" else "rejected", row_version=patch.row_version + 1)
        .execution_options(synchronize_session=False))
    if result.rowcount != 1:  # type: ignore[attr-defined]
        raise ApprovalError("concurrent_decision", "another decision was recorded first")
    try:
        await session.flush()
    except IntegrityError as exc:  # partial unique index: one active approval per patch
        raise ApprovalError("concurrent_decision", "an active approval already exists for this patch") from exc
    if decision == "rejected":  # a proposed patch has no active approval; revoke defensively all the same
        await _revoke_active_approvals(session, patch.id, actor_id=actor_id, reason="patch rejected")
    await session.refresh(patch)
    await chain.append(session, actor_id=actor_id, action=f"approval.{decision}", entity_type="patch", entity_id=patch.id,
                       decision=decision, details={"approval_id": str(approval.id), "patch_digest": patch.diff_digest,
                                                   "patch_version": patch.version, "baseline_sha": patch.source_commit,
                                                   "expires_at": approval.expires_at.isoformat(), "scope": "apply_to_lab"})
    incident = await session.get(Incident, patch.incident_id)
    if decision == "rejected" and incident is not None and incident.workflow_status in ("awaiting_approval", "verified"):
        await workflow.transition(session, incident, "patch_proposed", actor_id=actor_id,
                                  reason=f"patch v{patch.version} rejected: {(comment or '')[:200]}",
                                  basis={"approval_id": str(approval.id)})
    return approval


async def cancel(session: AsyncSession, approval: Approval, *, actor_id: str) -> Approval:
    result = await session.execute(update(Approval).where(Approval.id == approval.id, Approval.status == "active")
                                   .values(status="cancelled").execution_options(synchronize_session=False))
    if result.rowcount != 1:  # type: ignore[attr-defined]
        raise ApprovalError("invalid_state", "approval is not active")
    await session.execute(update(PatchCandidate).where(PatchCandidate.id == approval.patch_id,
                                                       PatchCandidate.status == "approved_for_lab")
                          .values(status="proposed", row_version=PatchCandidate.row_version + 1))
    await chain.append(session, actor_id=actor_id, action="approval.cancelled", entity_type="approval",
                       entity_id=approval.id, decision="cancelled")
    await session.refresh(approval)
    return approval


async def expire_approvals(session: AsyncSession) -> int:
    now = datetime.now(UTC)
    rows = (await session.execute(select(Approval).where(Approval.status == "active",
                                                         Approval.expires_at <= now))).scalars().all()
    for approval in rows:
        approval.status = "expired"
        await session.execute(update(PatchCandidate).where(PatchCandidate.id == approval.patch_id,
                                                           PatchCandidate.status == "approved_for_lab")
                              .values(status="proposed", row_version=PatchCandidate.row_version + 1))
        await chain.append(session, actor_id="ghosttrace:expiry", action="approval.expired", entity_type="approval",
                           entity_id=approval.id, decision="expired")
    if rows:
        await session.flush()
    return len(rows)


async def apply_to_lab(session: AsyncSession, patch: PatchCandidate, *, actor_id: str, roles: frozenset[str],
                       project_id: str) -> tuple[Approval, uuid.UUID]:
    """Consume the approval exactly once and dispatch the lab apply job."""

    if "approver" not in roles and "admin" not in roles:
        raise ApprovalError("forbidden", "approver role required", 403)
    # The approval alone is not enough: the patch itself must still be approved (a rejection may have won).
    patch = await _lock_patch(session, patch.id)
    if patch.status != "approved_for_lab":
        raise ApprovalError("invalid_patch_state", f"patch is {patch.status}; only an approved patch can be applied")
    approval = (await session.execute(select(Approval).where(Approval.patch_id == patch.id, Approval.status == "active")
                                      .order_by(Approval.created_at.desc()).limit(1))).scalar_one_or_none()
    now = datetime.now(UTC)
    if approval is None:
        raise ApprovalError("approval_required", "no active approval for this patch")
    if approval.expires_at <= now:
        approval.status = "expired"
        await session.flush()
        raise ApprovalError("approval_expired", "the approval expired; re-approval required")
    if approval.patch_digest != patch.diff_digest or approval.patch_version != patch.version:
        raise ApprovalError("patch_changed", "the patch changed after approval; re-approval required")
    target = await session.get(Target, patch.target_id)
    if target is None or target.environment != "lab" or not target.lab_repo_path:
        raise ApprovalError("lab_only", "apply-to-lab requires a lab target with a lab repository", 403)
    repo = LabRepo(Path(target.lab_repo_path))
    try:
        head = repo.head()
    except GitError as exc:
        raise ApprovalError("lab_repo_unavailable", str(exc)) from exc
    if head != approval.baseline_sha:
        approval.status = "revoked"
        await chain.append(session, actor_id="ghosttrace:apply", action="approval.revoked", entity_type="approval",
                           entity_id=approval.id, decision="revoked",
                           details={"reason": "baseline changed", "approved_baseline": approval.baseline_sha, "lab_head": head})
        await session.flush()
        raise ApprovalError("baseline_changed", "the lab baseline changed since approval; re-verify and re-approve")
    consumed = await session.execute(
        update(Approval).where(Approval.id == approval.id, Approval.status == "active", Approval.consumed_at.is_(None))
        .values(status="consumed", consumed_at=now).execution_options(synchronize_session=False))
    if consumed.rowcount != 1:  # type: ignore[attr-defined]
        raise ApprovalError("approval_consumed", "this approval was already used")
    try:
        applied_commit = repo.commit_patch(patch.diff_text, f"apply patch {patch.id} v{patch.version} (approval {approval.id})")
    except GitError as exc:
        raise ApprovalError("apply_conflict", f"patch no longer applies to the lab repository: {exc}") from exc
    service = "order-mcp" if any(f.startswith("src/support_target/order_mcp/") or f == "deploy/lab.env" for f in patch.files) else "order-api"
    job_id = await RunnerDispatcher(session).submit(
        RunnerJobSpec(kind="lab.apply_patch", target_id=str(target.id), timeout_seconds=1200, params={
            "patch_id": str(patch.id), "approval_id": str(approval.id), "patch_digest": patch.diff_digest,
            "diff": patch.diff_text, "baseline_sha": approval.baseline_sha, "applied_commit": applied_commit,
            "service": service}),
        owner_id=actor_id, project_id=project_id, idempotency_key=f"apply:{approval.id}")
    await session.execute(update(Approval).where(Approval.id == approval.id).values(consumed_by_job=job_id))
    await chain.append(session, actor_id=actor_id, action="patch.apply_requested", entity_type="patch", entity_id=patch.id,
                       details={"approval_id": str(approval.id), "applied_commit": applied_commit, "job_id": str(job_id),
                                "baseline_sha": approval.baseline_sha})
    await session.refresh(approval)
    return approval, job_id


@on_result("lab.apply_patch")
async def apply_result(session: AsyncSession, job: Job, result: RunnerResult | None, error: dict[str, Any] | None) -> None:
    patch = await session.get(PatchCandidate, uuid.UUID(job.payload["patch_id"]))
    target = await session.get(Target, patch.target_id) if patch else None
    if patch is None or target is None:
        return
    ok = result is not None and result.status == "succeeded"
    real = result is not None and result.execution_mode == "real"
    if ok and real:
        patch.status = "applied_to_lab"
        await chain.append(session, actor_id="ghosttrace:runner", action="patch.applied_to_lab", entity_type="patch",
                           entity_id=patch.id, decision="applied", details={"commit": job.payload["applied_commit"],
                                                                           "lab": dict(result.lab) if result else {}})
        return
    if ok and not real:
        # Simulated runner: the lab repository commit exists but no lab container changed.
        patch.risk = {**patch.risk, "lab_apply": {"execution_mode": "simulated", "commit": job.payload["applied_commit"],
                                                  "note": "simulated runner; not applied to a running lab"}}
        await chain.append(session, actor_id="ghosttrace:runner", action="patch.apply_simulated", entity_type="patch",
                           entity_id=patch.id, decision="simulated")
        return
    # Failure → rollback the lab repository tree to the approved baseline (history kept).
    repo = LabRepo(Path(target.lab_repo_path or "."))
    rollback = None
    try:
        rollback = repo.restore_tree(job.payload["baseline_sha"], f"rollback failed apply of patch {patch.id}")
    except GitError:
        rollback = None
    patch.status = "failed"
    patch.risk = {**patch.risk, "lab_apply": {"error": error or (result.error if result else None),
                                              "rollback_commit": rollback,
                                              "recovery": "lab repository restored to the approved baseline; "
                                                          "redeploy the lab service from that commit (lab.restore_fault) "
                                                          "if the container was partially updated"}}
    await chain.append(session, actor_id="ghosttrace:runner", action="patch.apply_failed", entity_type="patch",
                       entity_id=patch.id, decision="failed", details={"rollback_commit": rollback})
