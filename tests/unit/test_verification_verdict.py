# SPDX-License-Identifier: Apache-2.0
# Provenance: original
from __future__ import annotations

from ghosttrace.runner.executors.docker import (
    SandboxLimits,
    hardened_run_args,
    parse_pytest_summary,
)
from ghosttrace.runner.protocol import (
    EnvironmentReport,
    FailureSignature,
    RunnerResult,
    RunOutcome,
    TestRunReport,
    TestSelection,
)
from ghosttrace.verification.service import VerificationExpectation, verdict

SIG = FailureSignature(exception_type="KeyError", http_status=500, top_frame_function="build_order_view")
SHA = "a" * 40
LOCK = "sha256:" + "1" * 64
TESTS = TestSelection(failure_test="faults/GT-F001/test_failure.py", verification_test="faults/GT-F001/test_fixed.py",
                      regression_suite=["regression/test_orders.py", "regression/test_refunds.py"])
EXP = VerificationExpectation(signature=SIG, runs=3, baseline_sha=SHA, lock_digest=LOCK, tests=TESTS)


def report(ok: bool, selection: list[str]) -> TestRunReport:
    return TestRunReport(selection=selection, exit_code=0 if ok else 1, passed=2 if ok else 0, failed=0 if ok else 1,
                         errors=0, skipped=0, duration_ms=1)


def runs(before_fail: int, after_fail: int, n: int = 3, n_after: int | None = None) -> list[RunOutcome]:
    out = [RunOutcome(run_index=i, http_status=500 if i < before_fail else 200,
                      exception_type="KeyError" if i < before_fail else None,
                      top_frame_function="build_order_view" if i < before_fail else None, duration_ms=1) for i in range(n)]
    out += [RunOutcome(run_index=100 + i, http_status=500 if i < after_fail else 200,
                       exception_type="KeyError" if i < after_fail else None,
                       top_frame_function="build_order_view" if i < after_fail else None, duration_ms=1)
            for i in range(n if n_after is None else n_after)]
    return out


def env(**kw) -> EnvironmentReport:  # type: ignore[no-untyped-def]
    base = dict(source_commit=SHA, image_digest="sha256:" + "b" * 64, baseline_image_digest="sha256:" + "c" * 64,
                lock_digest=LOCK, resource_limits={"cpus": "1", "memory": "768m", "pids": "256"}, runner_version="0.1")
    base.update(kw)
    return EnvironmentReport(**base)


def result(**kw) -> RunnerResult:  # type: ignore[no-untyped-def]
    base = dict(execution_mode="real", status="succeeded", runs=runs(3, 0),
                before=report(True, ["/checks/" + TESTS.failure_test]),
                after=report(True, ["/checks/" + TESTS.verification_test]),
                regression=report(True, ["/checks/" + t for t in TESTS.regression_suite]), environment=env())
    base.update(kw)
    return RunnerResult(**base)


def test_passed_requires_everything() -> None:
    outcome, reasons, facts = verdict(result(), EXP)
    assert (outcome, reasons, facts["evidence_gaps"]) == ("PASSED", [], [])


def test_p0_empty_replays_with_green_reports_is_never_passed() -> None:
    """The reported P0: no replays at all + three green reports + succeeded + real."""

    outcome, reasons, _ = verdict(result(runs=[]), EXP)
    assert outcome == "INCONCLUSIVE"
    assert any("baseline replays" in r for r in reasons) and any("patched replays" in r for r in reasons)
    assert verdict(result(runs=[], environment=None), EXP)[0] == "INCONCLUSIVE"


def test_only_one_track_replayed_is_inconclusive() -> None:
    assert verdict(result(runs=runs(3, 0, n_after=0)), EXP)[0] == "INCONCLUSIVE"   # no after replays
    assert verdict(result(runs=runs(3, 0)[3:]), EXP)[0] == "INCONCLUSIVE"           # no before replays


def test_replay_count_must_equal_manifest_runs() -> None:
    assert verdict(result(runs=runs(2, 0, n=2)), EXP)[0] == "INCONCLUSIVE"          # 2 of 3 per track
    assert verdict(result(runs=runs(4, 0, n=4)), EXP)[0] == "INCONCLUSIVE"          # extra runs
    assert verdict(result(runs=runs(3, 0, n_after=2)), EXP)[0] == "INCONCLUSIVE"
    dup = runs(3, 0)
    dup[1] = dup[0]                                                                   # duplicate index 0
    assert verdict(result(runs=dup), EXP)[0] == "INCONCLUSIVE"


def test_missing_environment_proof_is_inconclusive() -> None:
    for broken in (None, env(source_commit="d" * 40), env(image_digest="unknown"), env(baseline_image_digest=None),
                   env(lock_digest=None), env(lock_digest="sha256:" + "9" * 64), env(resource_limits={}),
                   env(runner_version="")):
        assert verdict(result(environment=broken), EXP)[0] == "INCONCLUSIVE", broken


def test_manifest_without_lock_digest_cannot_prove_comparable_environment() -> None:
    exp = VerificationExpectation(signature=SIG, runs=3, baseline_sha=SHA, lock_digest=None, tests=TESTS)
    assert verdict(result(environment=env(lock_digest=None)), exp)[0] == "INCONCLUSIVE"


def test_reports_must_be_present_and_run_the_selected_tests() -> None:
    for field in ("before", "after", "regression"):
        assert verdict(result(**{field: None}), EXP)[0] == "INCONCLUSIVE", field
    assert verdict(result(after=report(True, ["/checks/other_test.py"])), EXP)[0] == "INCONCLUSIVE"
    assert verdict(result(regression=report(True, ["/checks/regression/test_orders.py"])), EXP)[0] == "INCONCLUSIVE"


def test_vague_signature_or_empty_regression_selection_is_inconclusive() -> None:
    vague = VerificationExpectation(signature=FailureSignature(top_frame_function="build_order_view"), runs=3,
                                    baseline_sha=SHA, lock_digest=LOCK, tests=TESTS)
    assert verdict(result(), vague)[0] == "INCONCLUSIVE"
    no_reg = VerificationExpectation(signature=SIG, runs=3, baseline_sha=SHA, lock_digest=LOCK,
                                     # the protocol already rejects this; model_construct checks the verdict's own guard
                                     tests=TestSelection.model_construct(failure_test=TESTS.failure_test,
                                                         verification_test=TESTS.verification_test, regression_suite=[]))
    assert verdict(result(regression=report(True, [])), no_reg)[0] == "INCONCLUSIVE"


def test_fix_not_proven_without_before_failure() -> None:
    assert verdict(result(before=report(False, ["/checks/" + TESTS.failure_test])), EXP)[0] == "INCONCLUSIVE"
    assert verdict(result(runs=runs(0, 0)), EXP)[0] == "INCONCLUSIVE"


def test_failed_when_after_or_regression_fail() -> None:
    assert verdict(result(after=report(False, ["/checks/" + TESTS.verification_test])), EXP)[0] == "FAILED"
    assert verdict(result(regression=report(False, ["/checks/" + t for t in TESTS.regression_suite])), EXP)[0] == "FAILED"
    assert verdict(result(runs=runs(3, 3)), EXP)[0] == "FAILED"


def test_flaky_and_blocked() -> None:
    assert verdict(result(runs=runs(2, 0)), EXP)[0] == "FLAKY"
    assert verdict(result(runs=runs(3, 1)), EXP)[0] == "FLAKY"
    assert verdict(result(status="failed", error={"code": "x"}), EXP)[0] == "BLOCKED"
    assert verdict(result(side_effects={"blocking": True}), EXP)[0] == "BLOCKED"


def test_simulated_results_need_the_same_evidence() -> None:
    sim_env = env(image_digest="simulated", baseline_image_digest="simulated")
    assert verdict(result(execution_mode="simulated", environment=sim_env), EXP)[0] == "PASSED"
    assert verdict(result(execution_mode="simulated", environment=sim_env, runs=[]), EXP)[0] == "INCONCLUSIVE"
    # a real run may not use the simulated placeholder digest
    assert verdict(result(environment=sim_env), EXP)[0] == "INCONCLUSIVE"


def test_hardened_docker_args() -> None:
    args = hardened_run_args(name="n", image="img", network="net", env={"A": "1"}, limits=SandboxLimits(),
                             labels={"ghosttrace.job": "j"})
    joined = " ".join(args)
    for flag in ("--cap-drop ALL", "--read-only", "no-new-privileges:true", "--pids-limit 256",
                 "--ulimit nproc=512:512", "--memory 768m",
                 "--network net", "--user 10001:10001", "--label ghosttrace.lab=true"):
        assert flag in joined
    assert "docker.sock" not in joined and "--privileged" not in joined


def test_hardened_args_refuse_dangerous_inputs() -> None:
    import pytest

    with pytest.raises(ValueError):
        hardened_run_args(name="n", image="i", network="x", env={}, limits=SandboxLimits(), labels={},
                          read_only_mounts={"/var/run/docker.sock": "/var/run/docker.sock"})
    with pytest.raises(ValueError):
        hardened_run_args(name="n", image="i", network="x", env={"OPENAI_API_KEY": "k"}, limits=SandboxLimits(), labels={})


def test_pytest_summary_parser() -> None:
    assert parse_pytest_summary("..F\n2 passed, 1 failed in 0.12s") == (2, 1, 0, 0)
    assert parse_pytest_summary("E\n1 error in 0.1s") == (0, 0, 0, 1)


def test_patched_replay_failing_differently_is_not_a_fix() -> None:
    """No longer matching the signature is not enough: a 5xx, an exception or no answer is still a failure."""

    def with_after(**kw) -> list[RunOutcome]:  # type: ignore[no-untyped-def]
        before = runs(3, 0)[:3]
        after = [RunOutcome(run_index=100 + i, duration_ms=1, **kw) for i in range(3)]
        return before + after

    for broken in ({"http_status": 503}, {"http_status": 500, "exception_type": "ValueError"},
                   {"http_status": None}, {"http_status": 200, "exception_type": "TimeoutError"}):
        outcome, reasons, facts = verdict(result(runs=with_after(**broken)), EXP)
        assert outcome == "FAILED", broken
        assert facts["after_replays_failing_differently"] == 3 and any("different failure" in r for r in reasons)
    assert verdict(result(runs=with_after(http_status=200)), EXP)[0] == "PASSED"


# ------------------------------------------------------------------ MCP tool-call replays (mcp-config-repair)
TOOL_SIG = FailureSignature(route="mcp:track_shipping", exception_type="connection_refused")
TOOL_EXP = VerificationExpectation(signature=TOOL_SIG, runs=3, baseline_sha=SHA, lock_digest=LOCK, tests=TESTS)


def tool_runs(after: list[dict]) -> list[RunOutcome]:  # type: ignore[type-arg]
    before = [RunOutcome(run_index=i, route="mcp:track_shipping", exception_type="connection_refused", exit_code=2,
                         duration_ms=1) for i in range(3)]
    return before + [RunOutcome(run_index=100 + i, duration_ms=1, **a) for i, a in enumerate(after)]


OK = {"route": "mcp:track_shipping", "exception_type": None, "exit_code": 0}


def test_a_successful_tool_call_replay_has_no_http_status_and_passes() -> None:
    """The shape seen on the lab host 2026-11-22: the fixed config made all 3 tool calls succeed,
    but the HTTP-only rule scored them as 'still error with a different failure'."""

    outcome, reasons, facts = verdict(result(runs=tool_runs([OK, OK, OK])), TOOL_EXP)
    assert (outcome, reasons) == ("PASSED", []) and facts["after_replays_failing_differently"] == 0


def test_tool_call_replays_that_fail_another_way_are_never_a_fix() -> None:
    for bad in ({**OK, "exception_type": "tool_error", "exit_code": 2},   # a different tool error
                {**OK, "exit_code": None},                               # no exit code: fail closed
                {**OK, "exit_code": 1},                                  # the probe failed
                {**OK, "route": "mcp:get_order"}):                       # another tool answered
        outcome, reasons, _ = verdict(result(runs=tool_runs([OK, OK, bad])), TOOL_EXP)
        assert outcome == "FAILED", bad
        assert any("different failure" in r for r in reasons)


def test_tool_call_still_refused_after_the_patch_is_not_passed() -> None:
    refused = {"route": "mcp:track_shipping", "exception_type": "connection_refused", "exit_code": 2}
    assert verdict(result(runs=tool_runs([refused] * 3)), TOOL_EXP)[0] == "FAILED"
    assert verdict(result(runs=tool_runs([OK, OK, refused])), TOOL_EXP)[0] == "FLAKY"


def test_http_replays_without_an_answer_still_fail() -> None:
    no_answer = runs(3, 0)
    no_answer[-1] = RunOutcome(run_index=102, http_status=None, duration_ms=1)
    assert verdict(result(runs=no_answer), EXP)[0] == "FAILED"
