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
  5. before and after ran in a comparable environment (same baseline commit and lock,
     both image digests, resource limits and runner version reported),
and the runner returned exactly ``manifest.runs`` replays per track. Any missing
evidence is INCONCLUSIVE, never PASSED (``evidence_gaps``).
Otherwise: FAILED, BLOCKED, FLAKY or INCONCLUSIVE. Simulated runs are recorded
with ``execution_mode=simulated`` and can never be ``verified`` (also enforced
by a database CHECK constraint). A real result is ``verified`` only when the
runner's signed evidence manifest was verified for this job (ADR-0015).
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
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
from ghosttrace.runner.attestation import is_attested
from ghosttrace.runner.dispatch import RunnerDispatcher, on_result
from ghosttrace.runner.protocol import (
    FailureSignature,
    RunnerResult,
    RunOutcome,
    TestRunReport,
    TestSelection,
)


class VerificationRefused(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _ok(report: TestRunReport | None) -> bool:
    return bool(report and report.exit_code == 0 and report.failed == 0 and report.errors == 0 and report.passed > 0)


AFTER_RUN_OFFSET = 100  # runners number post-patch replays from 100 (manifest.runs <= 10)
_IMAGE_DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")
_REQUIRED_LIMITS = ("cpus", "memory", "pids")


@dataclass(frozen=True)
class VerificationExpectation:
    """What the verification job asked for; the runner's result must prove every part of it."""

    signature: FailureSignature
    runs: int
    baseline_sha: str
    lock_digest: str | None
    tests: TestSelection

    @classmethod
    def from_payload(cls, payload: dict[str, Any]) -> VerificationExpectation:
        manifest = payload["manifest"]
        return cls(signature=FailureSignature.model_validate(manifest["expected_failure"]), runs=int(manifest["runs"]),
                   baseline_sha=str(payload["baseline_sha"]), lock_digest=manifest.get("lock_digest"),
                   tests=TestSelection.model_validate(payload["tests"]))


def signature_is_specific(sig: FailureSignature) -> bool:
    """A signature with no status and no exception type matches every run and proves nothing."""

    return sig.http_status is not None or sig.exception_type is not None


def _selected(report: TestRunReport, test: str) -> bool:
    return any(item == test or item.endswith("/" + test) for item in report.selection)


def _replay_gaps(runs: list[RunOutcome], expected: int, offset: int, label: str) -> list[str]:
    indices = [r.run_index for r in runs]
    want = list(range(offset, offset + expected))
    if sorted(indices) != want:
        return [f"{label} replays: expected exactly {expected} runs with indices {want[0]}..{want[-1]}, "
                f"got {len(indices)} ({sorted(indices)[:12]})"]
    return []


def _environment_gaps(result: RunnerResult, exp: VerificationExpectation) -> list[str]:
    env = result.environment
    if env is None:
        return ["no execution environment report"]
    gaps: list[str] = []
    if env.source_commit != exp.baseline_sha:
        gaps.append(f"environment source_commit {env.source_commit[:12]} is not the patch baseline {exp.baseline_sha[:12]}")
    simulated = result.execution_mode == "simulated"
    for name, value in (("patched image", env.image_digest), ("baseline image", env.baseline_image_digest)):
        if not value or not (_IMAGE_DIGEST.fullmatch(value) or (simulated and value == "simulated")):
            gaps.append(f"{name} digest missing or not a sha256 image id")
    if exp.lock_digest is None and not simulated:
        gaps.append("manifest has no dependency lock digest; environments cannot be shown comparable")
    elif env.lock_digest != exp.lock_digest:
        gaps.append("environment lock digest differs from the reproduction manifest")
    missing_limits = [k for k in _REQUIRED_LIMITS if not env.resource_limits.get(k)]
    if missing_limits:
        gaps.append(f"resource limits not reported: {missing_limits}")
    if not env.runner_version:
        gaps.append("runner version not reported")
    return gaps


def evidence_gaps(result: RunnerResult, exp: VerificationExpectation) -> list[str]:
    """Every missing or mismatched piece of evidence. Any gap means INCONCLUSIVE, never PASSED."""

    gaps: list[str] = []
    if not signature_is_specific(exp.signature):
        gaps.append("failure signature has neither HTTP status nor exception type")
    if not exp.tests.regression_suite:
        gaps.append("no frozen regression suite selected")
    before_runs = [r for r in result.runs if r.run_index < AFTER_RUN_OFFSET]
    after_runs = [r for r in result.runs if r.run_index >= AFTER_RUN_OFFSET]
    gaps += _replay_gaps(before_runs, exp.runs, 0, "baseline")
    gaps += _replay_gaps(after_runs, exp.runs, AFTER_RUN_OFFSET, "patched")
    for label, report, wanted in (("baseline failure test", result.before, [exp.tests.failure_test]),
                                  ("patched verification test", result.after, [exp.tests.verification_test]),
                                  ("regression suite", result.regression, list(exp.tests.regression_suite))):
        if report is None:
            gaps.append(f"{label} report missing")
            continue
        not_run = [t for t in wanted if not _selected(report, t)]
        if not_run:
            gaps.append(f"{label} did not run the selected tests {not_run[:5]}")
    gaps += _environment_gaps(result, exp)
    return gaps


def still_errors(run: RunOutcome, signature: FailureSignature) -> bool:
    """Does a patched replay that no longer matches the signature still fail some other way?

    HTTP replays: no answer, a 5xx or an exception. MCP tool-call replays (spec
    ``mcp-config-repair``) have no HTTP status by design: they succeed only when the probe exited 0
    on the same tool route with no error class; a missing exit code counts as failure (fail closed).
    """

    if (signature.route or "").startswith("mcp:"):
        return run.route != signature.route or run.exception_type is not None or run.exit_code != 0
    return run.http_status is None or run.http_status >= 500 or run.exception_type is not None


def verdict(result: RunnerResult, expectation: VerificationExpectation) -> tuple[str, list[str], dict[str, Any]]:
    """Pure verdict function (unit-testable). Returns (result, reasons, facts).

    Fail closed: PASSED needs the exact number of baseline replays all matching the failure
    signature, the exact number of patched replays none matching it, the three test reports for
    the selected tests, and a complete environment proof. Any missing evidence is INCONCLUSIVE.
    """

    signature = expectation.signature
    if result.status != "succeeded":
        return "BLOCKED", [f"runner reported failure: {(result.error or {}).get('code', 'unknown')}"], {}
    before_present = _ok(result.before)
    after_ok = _ok(result.after)
    regression_ok = _ok(result.regression)
    replays = list(result.runs)
    after_runs = [r for r in replays if r.run_index >= AFTER_RUN_OFFSET]
    before_runs = [r for r in replays if r.run_index < AFTER_RUN_OFFSET]
    still_failing = [r for r in after_runs if matches(r, signature)]
    # A patched replay that no longer matches the signature but still errors (5xx, an exception,
    # or no HTTP answer at all) is not a fix: the failure only changed shape.
    failing_differently = [r for r in after_runs if not matches(r, signature) and still_errors(r, signature)]
    before_matching = [r for r in before_runs if matches(r, signature)]
    gaps = evidence_gaps(result, expectation)
    facts = {"before_failure_present": before_present, "after_verification_passed": after_ok,
             "regression_passed": regression_ok, "expected_runs_per_track": expectation.runs,
             "before_replays": len(before_runs), "before_replays_matching": len(before_matching),
             "after_replays": len(after_runs), "after_replays_still_failing": len(still_failing),
             "after_replays_failing_differently": len(failing_differently),
             "evidence_gaps": gaps, "side_effects": result.side_effects}
    if result.side_effects.get("blocking"):
        return "BLOCKED", ["side effects or security block reported by the runner"], facts
    if gaps:
        return "INCONCLUSIVE", ["required verification evidence is missing or does not match the job", *gaps], facts
    if not before_present or not before_matching:
        return "INCONCLUSIVE", ["the failure was not present on the unpatched baseline; the fix cannot be proven"], facts
    if len(before_matching) < len(before_runs):
        return "FLAKY", ["the baseline failure did not reproduce in every run"], facts
    if still_failing and len(still_failing) < len(after_runs):
        return "FLAKY", ["the patched build still failed in some runs"], facts
    reasons: list[str] = []
    if not after_ok or still_failing:
        reasons.append("the patched build still fails the verification test or replay")
    if failing_differently:
        reasons.append(f"{len(failing_differently)} patched replay(s) still error with a different failure")
    if not regression_ok:
        reasons.append("frozen regression suite failed")
    if reasons:
        return "FAILED", reasons, facts
    # Final guard: the PASSED facts must hold exactly (defence against future edits above).
    if not (len(before_matching) == len(before_runs) == expectation.runs and not still_failing and not failing_differently
            and len(after_runs) == expectation.runs and after_ok and regression_ok and before_present):
        return "INCONCLUSIVE", ["internal consistency check failed"], facts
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
        outcome, reasons, facts = verdict(result, VerificationExpectation.from_payload(job.payload))
        run.execution_mode = result.execution_mode
        run.result = outcome
        attested = is_attested(job)
        # ADR-0015: "real" is the runner's claim; verified also needs its signed manifest to verify.
        run.verified = outcome == "PASSED" and result.execution_mode == "real" and attested
        if outcome == "PASSED" and result.execution_mode == "simulated":
            reasons = ["simulated runner: flow validated, no real sandbox execution — not a verified result"]
        elif outcome == "PASSED" and not attested:
            reasons = ["runner result is not attested by a provisioned node key — not a verified result"]
        facts = {**facts, "attestation": {k: (job.attestation or {}).get(k)
                                          for k in ("status", "key_fingerprint", "manifest_digest")}}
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
