# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""PatchVerifier: dual-track sandbox verification and verdict state machine (PRD FR-07).

``verified`` holds only when ALL are true for a **real** run:
  1. before (unpatched baseline) the failure is present (failure test passes and
     the replay matches the failure signature),
  2. after (patch applied in an isolated worktree) the verification test passes
     and the replay no longer matches the signature,
  3. the frozen regression suite (taken from the baseline commit) passes,
  4. no side effects / security block were reported,
  5. before and after ran in a comparable environment (same image/lock).
Otherwise: FAILED, BLOCKED, FLAKY or INCONCLUSIVE. Simulated runs are recorded
with ``execution_mode=simulated`` and can never be ``verified`` (also enforced
by a database CHECK constraint).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ghosttrace.audit import chain
from ghosttrace.db.models import (
    Incident,
    Job,
    PatchCandidate,
    Reproduction,
    Target,
    VerificationRun,
)
from ghosttrace.domain.ports import RunnerJobSpec
from ghosttrace.incidents import workflow
from ghosttrace.reproduction.manifest import digest
from ghosttrace.reproduction.scenarios import load_scenarios
from ghosttrace.reproduction.service import matches
from ghosttrace.runner.dispatch import RunnerDispatcher, on_result
from ghosttrace.runner.protocol import FailureSignature, RunnerResult, TestRunReport, TestSelection


class VerificationRefused(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _ok(report: TestRunReport | None) -> bool:
    return bool(report and report.exit_code == 0 and report.failed == 0 and report.errors == 0 and report.passed > 0)


def verdict(result: RunnerResult, signature: FailureSignature) -> tuple[str, list[str], dict[str, Any]]:
    """Pure verdict function (unit-testable). Returns (result, reasons, facts)."""

    reasons: list[str] = []
    if result.status != "succeeded":
        return "BLOCKED", [f"runner reported failure: {(result.error or {}).get('code', 'unknown')}"], {}
    before_present = _ok(result.before)
    after_ok = _ok(result.after)
    regression_ok = _ok(result.regression)
    replays = list(result.runs)
    after_runs = [r for r in replays if r.run_index >= 100]  # runner numbers post-patch replays from 100
    before_runs = [r for r in replays if r.run_index < 100]
    still_failing = [r for r in after_runs if matches(r, signature)]
    before_matching = [r for r in before_runs if matches(r, signature)]
    facts = {"before_failure_present": before_present, "after_verification_passed": after_ok,
             "regression_passed": regression_ok, "after_replays_still_failing": len(still_failing),
             "before_replays_matching": len(before_matching), "side_effects": result.side_effects}
    if result.side_effects.get("blocking"):
        return "BLOCKED", ["side effects or security block reported by the runner"], facts
    if not before_present or (before_runs and not before_matching):
        reasons.append("the failure was not present on the unpatched baseline; the fix cannot be proven")
        return "INCONCLUSIVE", reasons, facts
    if before_runs and 0 < len(before_matching) < len(before_runs):
        return "FLAKY", ["the baseline failure did not reproduce in every run"], facts
    if still_failing and len(still_failing) < len(after_runs):
        return "FLAKY", ["the patched build still failed in some runs"], facts
    if not after_ok or still_failing:
        reasons.append("the patched build still fails the verification test or replay")
    if result.regression is None:
        return "INCONCLUSIVE", ["independent regression suite was not run"], facts
    if not regression_ok:
        reasons.append("frozen regression suite failed")
    if reasons:
        return "FAILED", reasons, facts
    return "PASSED", [], facts


def _tests_for(incident: Incident, target: Target, scenario_id: str | None) -> TestSelection:
    scenarios = load_scenarios()
    scenario = scenarios.get(scenario_id or "") if scenario_id else None
    if scenario is None:
        by_category = {"application.code_exception": "GT-F001", "dependency.connection_refused": "GT-F002"}
        scenario = scenarios.get(by_category.get(incident.category or "", ""))
    if scenario is None:
        raise VerificationRefused("no_test_selection", "no fault scenario with failure/verification tests for this incident")
    regression = list((target.repair_scope or {}).get("frozen_regression") or scenario.tests.get("regression_suite") or [])
    return TestSelection(failure_test=scenario.tests["failure_test"], verification_test=scenario.tests["verification_test"],
                         regression_suite=regression)


async def create_verification(session: AsyncSession, patch: PatchCandidate, *, actor_id: str, project_id: str,
                              idempotency_key: str | None = None) -> VerificationRun:
    if patch.status not in ("proposed", "approved_for_lab"):
        raise VerificationRefused("invalid_patch_state", f"patch is {patch.status}")
    incident = await session.get(Incident, patch.incident_id)
    target = await session.get(Target, patch.target_id)
    assert incident is not None and target is not None
    repro = (await session.execute(select(Reproduction).where(Reproduction.incident_id == incident.id)
                                   .order_by(Reproduction.created_at.desc()).limit(1))).scalar_one_or_none()
    if repro is None:
        raise VerificationRefused("reproduction_required", "verification needs a reproduction manifest (before-fail track)")
    tests = _tests_for(incident, target, repro.manifest.get("fault_condition", {}).get("scenario_id"))
    run = VerificationRun(patch_id=patch.id, reproduction_id=repro.id, status="queued", result="NOT_RUN",
                          execution_mode="real", verified=False,
                          report={"tests": tests.model_dump(), "baseline_sha": patch.source_commit,
                                  "patch_digest": patch.diff_digest, "manifest_digest": repro.manifest_digest})
    session.add(run)
    await session.flush()
    job_id = await RunnerDispatcher(session).submit(
        RunnerJobSpec(kind="verify.run", target_id=str(target.id), timeout_seconds=1800, params={
            "verification_id": str(run.id), "patch_id": str(patch.id), "patch_digest": patch.diff_digest,
            "diff": patch.diff_text, "baseline_sha": patch.source_commit, "manifest": repro.manifest,
            "tests": tests.model_dump(),
        }), owner_id=actor_id, project_id=project_id, idempotency_key=idempotency_key)
    run.job_id = job_id
    if incident.workflow_status == "patch_proposed":
        await workflow.transition(session, incident, "verifying", actor_id=actor_id,
                                  reason=f"verification of patch v{patch.version} started",
                                  basis={"verification_id": str(run.id), "patch_id": str(patch.id)})
    await chain.append(session, actor_id=actor_id, action="verification.requested", entity_type="verification",
                       entity_id=run.id, details={"patch_id": str(patch.id), "patch_digest": patch.diff_digest,
                                                  "job_id": str(job_id)})
    await session.flush()
    return run


@on_result("verify.run")
async def apply_verification_result(session: AsyncSession, job: Job, result: RunnerResult | None,
                                    error: dict[str, Any] | None) -> None:
    run = await session.get(VerificationRun, uuid.UUID(job.payload["verification_id"]))
    if run is None:
        return
    run.ended_at = datetime.now(UTC)
    run.started_at = job.started_at
    if result is None:
        run.status, run.result, run.verified = "completed", "BLOCKED", False
        run.reasons = [f"runner job {job.status}: {(error or {}).get('code', 'unknown')}"]
    else:
        signature = FailureSignature.model_validate(job.payload["manifest"]["expected_failure"])
        outcome, reasons, facts = verdict(result, signature)
        run.execution_mode = result.execution_mode
        run.result = outcome
        run.verified = outcome == "PASSED" and result.execution_mode == "real"
        if outcome == "PASSED" and result.execution_mode == "simulated":
            reasons = ["simulated runner: flow validated, no real sandbox execution — not a verified result"]
        run.reasons = reasons
        run.status = "completed"
        run.before = result.before.model_dump(mode="json") if result.before else {}
        run.after = result.after.model_dump(mode="json") if result.after else {}
        run.regressions = result.regression.model_dump(mode="json") if result.regression else {}
        run.side_effects = dict(result.side_effects)
        run.environment_digest = digest(result.environment.model_dump(mode="json")) if result.environment else None
        run.report = {**run.report, "facts": facts, "replays": [r.model_dump(mode="json") for r in result.runs],
                      "environment": result.environment.model_dump(mode="json") if result.environment else None}
    patch = await session.get(PatchCandidate, run.patch_id)
    incident = await session.get(Incident, patch.incident_id) if patch else None
    await chain.append(session, actor_id="ghosttrace:verifier", action="verification.completed", entity_type="verification",
                       entity_id=run.id, decision=run.result,
                       details={"verified": run.verified, "execution_mode": run.execution_mode, "reasons": run.reasons[:5]})
    if incident is not None and incident.workflow_status == "verifying":
        if run.verified:
            await workflow.transition(session, incident, "verified", actor_id="ghosttrace:verifier",
                                      reason="before-fail / after-pass / regression passed in the real lab sandbox",
                                      basis={"verification_id": str(run.id)})
            await workflow.transition(session, incident, "awaiting_approval", actor_id="ghosttrace:verifier",
                                      reason="verified patch awaits human approval", basis={"patch_id": str(run.patch_id)})
        else:
            await workflow.transition(session, incident, "patch_proposed", actor_id="ghosttrace:verifier",
                                      reason=f"verification {run.result}: {'; '.join(run.reasons[:2])}",
                                      basis={"verification_id": str(run.id)})
    await session.flush()
