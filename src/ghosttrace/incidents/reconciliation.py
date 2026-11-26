# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Reconcile historical incident workflows with their recorded evidence (spec incident-workflow-reconciliation).

The vendored recovery gate resolved some incidents (``state = resolved``) while their GhostTrace repair stopped half
way (``patch_proposed`` / ``awaiting_approval`` …). ``build_plan`` classifies each one from stored rows only — alert
recovery evidence, patches, approvals, lab applies, experiments — and proposes one transition with its reason:

* ``RB`` — every alert was resolved by a business success of its own operation, not during this incident's own
  lab apply → workflow ``resolved``, saying whose change it followed (another run, or none).
* ``RH`` — the gate passed on ``/health`` successes under the rule before ``fb2fdb0`` and the fault was removed by a
  verified, attested restore → workflow ``cancelled``; never ``resolved`` (that would claim a recovery).
* anything else is left alone and reported.

Separately, an ``approved_for_lab`` patch whose approvals are all settled (expired / revoked / …) goes back to
``proposed``. ``apply_plan`` re-computes the plan under row locks and writes only if its digest is the one a human
reviewed; every change is an appended transition row and an audit-chain event. Nothing recorded is rewritten.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import String, cast, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ghosttrace.approval.service import (
    ApprovalError,
    orphaned_approval,
    reconcile_orphaned_approval,
)
from ghosttrace.audit import chain
from ghosttrace.db.models import (
    Approval,
    Diagnosis,
    Incident,
    IncidentTransition,
    Job,
    LabApply,
    LabExperiment,
    PatchCandidate,
    Reproduction,
    VerificationRun,
)
from ghosttrace.incidents import workflow
from ghosttrace.incidents.recovery_evidence import AlertRecovery, alert_recoveries
from ghosttrace.jobs.queue import TERMINAL
from ghosttrace.lab.experiments import LIVE

ACTOR = workflow.RECONCILE_ACTOR
APPLY_TERMINAL = ("business_recovered", "simulated", "rolled_back", "aborted")
DONE = ("resolved", "cancelled")
LEGACY_RULE = "fb2fdb0"
QUIET_PERIOD = timedelta(hours=1)  # no workflow change for this long before an incident is reconciled


class PlanChanged(RuntimeError):
    """The records changed since the plan was reviewed; nothing was written."""


@dataclass
class IncidentPlan:
    incident_id: str
    row_version: int
    workflow_status: str
    category: str | None
    klass: str  # RB | RH | skip
    action: str | None  # resolved | cancelled | None
    reason: str
    attribution: str | None = None
    alerts: list[dict[str, Any]] = field(default_factory=list)
    patches: list[dict[str, Any]] = field(default_factory=list)
    experiments: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class PatchPlan:
    patch_id: str
    incident_id: str
    version: int
    row_version: int
    action: str  # proposed
    approvals: list[dict[str, Any]]


@dataclass
class Plan:
    generated_at: str
    plan_digest: str
    incidents: list[IncidentPlan]
    patches: list[PatchPlan]

    def as_dict(self) -> dict[str, Any]:
        return {"generated_at": self.generated_at, "plan_digest": self.plan_digest,
                "incidents": [asdict(i) for i in self.incidents], "patches": [asdict(p) for p in self.patches],
                "counts": {"resolved": sum(i.action == "resolved" for i in self.incidents),
                           "cancelled": sum(i.action == "cancelled" for i in self.incidents),
                           "skipped": sum(i.action is None for i in self.incidents),
                           "patches_to_proposed": len(self.patches)}}


def _digest(incidents: list[IncidentPlan], patches: list[PatchPlan]) -> str:
    actionable = [{"incident": i.incident_id, "row_version": i.row_version, "from": i.workflow_status,
                   "action": i.action, "class": i.klass,
                   "evidence": sorted(a["recovery_event_id"] or a["alert_id"] for a in i.alerts)}
                  for i in incidents if i.action]
    body = {"incidents": sorted(actionable, key=lambda x: str(x["incident"])),
            "patches": sorted(({"patch": p.patch_id, "row_version": p.row_version, "action": p.action}
                               for p in patches), key=lambda x: str(x["patch"]))}
    return "sha256:" + hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


async def _patch_facts(session: AsyncSession, patch: PatchCandidate) -> dict[str, Any]:
    verification = (await session.execute(select(VerificationRun).where(VerificationRun.patch_id == patch.id)
                                          .order_by(VerificationRun.created_at.desc()).limit(1))).scalar_one_or_none()
    approvals = (await session.execute(select(Approval.id, Approval.status).where(Approval.patch_id == patch.id)
                                       .order_by(Approval.created_at))).all()
    applies = (await session.execute(select(LabApply.id, LabApply.status).where(LabApply.patch_id == patch.id)
                                     .order_by(LabApply.created_at))).all()
    return {"patch_id": str(patch.id), "version": patch.version, "status": patch.status,
            "source_commit": patch.source_commit,
            "verification": None if verification is None else {
                "id": str(verification.id), "result": verification.result,
                "execution_mode": verification.execution_mode, "verified": verification.verified},
            "approvals": [{"id": str(a), "status": s} for a, s in approvals],
            "lab_applies": [{"id": str(a), "status": s} for a, s in applies]}


async def _experiments(session: AsyncSession, commits: set[str]) -> list[LabExperiment]:
    if not commits:
        return []
    rows = (await session.execute(select(LabExperiment).order_by(LabExperiment.created_at))).scalars().all()
    return [e for e in rows if str((e.inject_result or {}).get("faulty_commit")) in commits]


def _experiment_facts(e: LabExperiment) -> dict[str, Any]:
    ev = e.restore_evidence or {}
    return {"experiment_id": str(e.id), "scenario_id": e.scenario_id, "status": e.status,
            "faulty_commit": (e.inject_result or {}).get("faulty_commit"), "restore_reason": e.restore_reason,
            "restore_requested_by": e.restore_requested_by, "ended_at": e.ended_at.isoformat() if e.ended_at else None,
            "restore_verified": ev.get("restore_verified") is True, "attested": ev.get("attested") is True}


async def _active_work(session: AsyncSession, incident: Incident, patches: list[PatchCandidate],
                       experiments: list[LabExperiment]) -> str | None:
    pids = [p.id for p in patches]
    if pids and (await session.execute(select(Approval.id).where(Approval.patch_id.in_(pids),
                                                                 Approval.status == "active").limit(1))).first():
        return "an approval is active"
    if pids and (await session.execute(select(LabApply.id).where(
            LabApply.patch_id.in_(pids), LabApply.status.not_in(APPLY_TERMINAL)).limit(1))).first():
        return "a lab apply is not finished"
    live = [e for e in experiments if e.status in LIVE]
    if live:
        return f"experiment {live[0].id} is {live[0].status}"
    ids = {str(incident.id), *(str(p) for p in pids)}
    ids |= {str(i) for i in (await session.execute(select(Diagnosis.id).where(Diagnosis.incident_id == incident.id))).scalars()}
    repro_rows = await session.execute(select(Reproduction.id, Reproduction.status, Reproduction.job_id)
                                       .where(Reproduction.incident_id == incident.id))
    repro = [tuple(r) for r in repro_rows.all()]
    verif: list[tuple[Any, ...]] = []
    if pids:
        verif_rows = await session.execute(select(VerificationRun.id, VerificationRun.status, VerificationRun.job_id)
                                           .where(VerificationRun.patch_id.in_(pids)))
        verif = [tuple(r) for r in verif_rows.all()]
    if any(status == "queued" for _, status, _ in repro + verif):
        return "a reproduction or verification is queued"
    ids |= {str(i) for i, _, _ in repro + verif}
    job_ids = [j for _, _, j in repro + verif if j]
    clauses = [cast(Job.payload, String).contains(i) for i in sorted(ids)]
    if job_ids:
        clauses.append(Job.id.in_(job_ids))
    job = (await session.execute(select(Job.id, Job.kind).where(Job.status.not_in(TERMINAL), or_(*clauses))
                                 .limit(1))).first()
    return f"job {job[0]} ({job[1]}) is not finished" if job else None


async def _recent_change(session: AsyncSession, incident: Incident, now: datetime) -> IncidentTransition | None:
    """The latest workflow change if it is within the quiet period: someone may still be working on it.

    Not "any person after the recovery": on the lab host the gate resolved the RH incidents ~18 s after the fault
    (rule before fb2fdb0) and the operator's repair went on normally afterwards (verification, rejection). A person's
    post-mortem is a move to ``investigating``, which is outside ``RECONCILE_FROM`` and never touched."""

    latest = (await session.execute(select(IncidentTransition).where(IncidentTransition.incident_id == incident.id)
                                    .order_by(IncidentTransition.created_at.desc()).limit(1))).scalar_one_or_none()
    return latest if latest is not None and now - latest.created_at < QUIET_PERIOD else None


def _patch_words(patches: list[dict[str, Any]]) -> str:
    if not patches:
        return "no patch"
    return ", ".join(f"patch v{p['version']} {p['status']}" for p in patches)


def _attribution_words(items: list[AlertRecovery]) -> str:
    refs = [i.attribution_ref for i in items if i.attribution == "other_run"]
    if not refs:
        return "natural recovery: no lab apply and no other experiment at the time of the successes"
    ref = refs[0]
    if ref.get("kind") == "lab_apply":
        return (f"recovered during another run: lab apply {ref['lab_apply_id'][:8]} of patch {ref['patch_id'][:8]}"
                + (f" (incident {ref['incident_id'][:8]})" if ref.get("incident_id") else ""))
    return f"recovered during another run: experiment {ref['experiment_id'][:8]} ({ref.get('scenario_id')})"


async def _classify(session: AsyncSession, incident: Incident) -> IncidentPlan:
    patches = list((await session.execute(select(PatchCandidate).where(PatchCandidate.incident_id == incident.id)
                                          .order_by(PatchCandidate.version))).scalars())
    patch_facts = [await _patch_facts(session, p) for p in patches]
    experiments = await _experiments(session, {p.source_commit for p in patches})
    items = await alert_recoveries(session, incident)
    plan = IncidentPlan(incident_id=str(incident.id), row_version=incident.row_version,
                        workflow_status=incident.workflow_status, category=incident.category, klass="skip",
                        action=None, reason="", alerts=[asdict(i) for i in items], patches=patch_facts,
                        experiments=[_experiment_facts(e) for e in experiments])
    if (busy := await _active_work(session, incident, patches, experiments)) is not None:
        plan.reason = f"active work: {busy}"
        return plan
    if incident.workflow_status not in workflow.RECONCILE_FROM:
        plan.reason = (f"workflow {incident.workflow_status} is not a half-finished repair"
                       + (" (an investigation, e.g. a post-mortem, is left to the people doing it)"
                          if incident.workflow_status == "investigating" else ""))
        return plan
    if (recent := await _recent_change(session, incident, datetime.now(UTC))) is not None:
        plan.reason = (f"changed recently ({recent.actor_id}: {recent.from_status} -> {recent.to_status} at "
                       f"{recent.created_at.isoformat()}); waiting for the {int(QUIET_PERIOD.total_seconds())} s quiet period")
        return plan
    if any(p.status == "applied_to_lab" for p in patches):
        plan.reason = "a patch of this incident is applied_to_lab: the recovery sweep owns this case"
        return plan
    kinds = {i.evidence for i in items}
    if not items or kinds & {"open", "other"}:
        plan.reason = "needs review: alert recovery evidence is " + (", ".join(sorted(kinds)) or "missing")
        return plan
    if kinds == {"business"}:
        if any(i.attribution == "own_patch" for i in items):
            plan.reason = "needs review: a success came during this incident's own lab apply, yet no patch is applied"
            return plan
        plan.klass, plan.action = "RB", "resolved"
        plan.attribution = "other_run" if any(i.attribution == "other_run" for i in items) else "natural"
        plan.reason = (f"reconciled: business recovered, but not by a patch of this incident ({_attribution_words(items)}); "
                       f"{_patch_words(patch_facts)}; every alert was resolved by a success of its own operation")
        return plan
    restored = [e for e in plan.experiments if e["status"] == "restored" and e["restore_verified"] and e["attested"]]
    if not experiments or len(restored) != len(experiments):
        plan.reason = ("needs review: the recovery gate passed on /health successes and no verified, attested restore "
                       "of this incident's experiment is recorded")
        return plan
    plan.klass, plan.action = "RH", "cancelled"
    last = restored[-1]
    plan.reason = (f"reconciled: the recovery gate passed on /health successes under the rule before {LEGACY_RULE}, "
                   f"which is not evidence of business recovery; the fault was removed by the verified, attested restore "
                   f"of experiment {last['experiment_id'][:8]} ({last['restore_reason'] or 'restore'}); "
                   f"no patch of this incident was applied ({_patch_words(patch_facts)})")
    return plan


async def build_plan(session: AsyncSession, *, project_id: uuid.UUID, lock: bool = False) -> Plan:
    """Read-only unless ``lock``: then the candidate incident and patch rows are locked ``FOR UPDATE`` (in id order)."""

    query = select(Incident).where(Incident.project_id == project_id, Incident.state == "resolved",
                                   Incident.workflow_status.not_in(DONE)).order_by(Incident.id)
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    incidents = [await _classify(session, i) for i in (await session.execute(query)).scalars().all()]
    pquery = (select(PatchCandidate).join(Incident, Incident.id == PatchCandidate.incident_id)
              .where(Incident.project_id == project_id, PatchCandidate.status == "approved_for_lab")
              .order_by(PatchCandidate.id))
    if lock:
        pquery = pquery.with_for_update(of=PatchCandidate).execution_options(populate_existing=True)
    patch_plans: list[PatchPlan] = []
    for patch in (await session.execute(pquery)).scalars().all():
        approvals = await orphaned_approval(session, patch)
        if approvals is None:
            continue
        owner = await session.get(Incident, patch.incident_id)
        if owner is not None and await _active_work(session, owner, [patch], await _experiments(session, {patch.source_commit})):
            continue
        patch_plans.append(PatchPlan(patch_id=str(patch.id), incident_id=str(patch.incident_id), version=patch.version,
                                     row_version=patch.row_version, action="proposed",
                                     approvals=[{"id": str(a.id), "status": a.status} for a in approvals]))
    return Plan(generated_at=datetime.now(UTC).isoformat(), plan_digest=_digest(incidents, patch_plans),
                incidents=incidents, patches=patch_plans)


async def apply_plan(session: AsyncSession, *, project_id: uuid.UUID, plan_digest: str, actor_id: str) -> dict[str, Any]:
    """Re-compute the plan under row locks; write only if it is exactly the reviewed one (else ``PlanChanged``)."""

    plan = await build_plan(session, project_id=project_id, lock=True)
    if plan.plan_digest != plan_digest:
        raise PlanChanged(f"the records changed since the plan was generated (now {plan.plan_digest})")
    applied: list[dict[str, Any]] = []
    for item in plan.incidents:
        if item.action is None:
            continue
        incident = await session.get(Incident, uuid.UUID(item.incident_id))
        assert incident is not None
        basis = {"reconcile": True, "plan_digest": plan.plan_digest, "class": item.klass, "requested_by": actor_id,
                 "attribution": item.attribution,
                 "alerts": [{k: a[k] for k in ("alert_id", "evidence", "recovery_operation", "recovery_event_id",
                                               "attribution", "attribution_ref")} for a in item.alerts],
                 "patches": [{k: p[k] for k in ("patch_id", "version", "status", "approvals", "lab_applies")}
                             for p in item.patches],
                 "experiments": item.experiments}
        try:
            await workflow.transition(session, incident, item.action, actor_id=ACTOR, reason=item.reason, basis=basis,
                                      expected_version=item.row_version, reconcile=True)
        except workflow.ConcurrentModification as exc:
            raise PlanChanged(str(exc)) from exc
        applied.append({"incident_id": item.incident_id, "class": item.klass, "to": item.action})
    patched: list[dict[str, Any]] = []
    for p in plan.patches:
        patch = await session.get(PatchCandidate, uuid.UUID(p.patch_id))
        assert patch is not None
        try:
            await reconcile_orphaned_approval(session, patch, actor_id=ACTOR, expected_version=p.row_version,
                                              plan_digest=plan.plan_digest)
        except ApprovalError as exc:
            raise PlanChanged(str(exc)) from exc
        patched.append({"patch_id": p.patch_id, "to": "proposed"})
    summary = {"plan_digest": plan.plan_digest, "requested_by": actor_id, "incidents": applied, "patches": patched}
    await chain.append(session, actor_id=actor_id, action="reconcile.applied", entity_type="reconciliation",
                       entity_id=plan.plan_digest, decision="applied", details=summary)
    await session.flush()
    return summary
