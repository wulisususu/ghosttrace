# SPDX-License-Identifier: Apache-2.0
# Provenance: original
from __future__ import annotations

from ghosttrace.runner.executors.docker import (
    SandboxLimits,
    hardened_run_args,
    parse_pytest_summary,
)
from ghosttrace.runner.protocol import FailureSignature, RunnerResult, RunOutcome, TestRunReport
from ghosttrace.verification.service import verdict

SIG = FailureSignature(exception_type="KeyError", http_status=500, top_frame_function="build_order_view")


def report(ok: bool) -> TestRunReport:
    return TestRunReport(selection=["t"], exit_code=0 if ok else 1, passed=2 if ok else 0, failed=0 if ok else 1,
                         errors=0, skipped=0, duration_ms=1)


def runs(before_fail: int, after_fail: int, n: int = 3) -> list[RunOutcome]:
    out = [RunOutcome(run_index=i, http_status=500 if i < before_fail else 200,
                      exception_type="KeyError" if i < before_fail else None,
                      top_frame_function="build_order_view" if i < before_fail else None, duration_ms=1) for i in range(n)]
    out += [RunOutcome(run_index=100 + i, http_status=500 if i < after_fail else 200,
                       exception_type="KeyError" if i < after_fail else None,
                       top_frame_function="build_order_view" if i < after_fail else None, duration_ms=1) for i in range(n)]
    return out


def result(**kw) -> RunnerResult:  # type: ignore[no-untyped-def]
    base = dict(execution_mode="real", status="succeeded", runs=runs(3, 0), before=report(True), after=report(True),
                regression=report(True))
    base.update(kw)
    return RunnerResult(**base)


def test_passed_requires_everything() -> None:
    assert verdict(result(), SIG)[0] == "PASSED"


def test_fix_not_proven_without_before_failure() -> None:
    assert verdict(result(before=report(False)), SIG)[0] == "INCONCLUSIVE"
    assert verdict(result(runs=runs(0, 0)), SIG)[0] == "INCONCLUSIVE"


def test_failed_when_after_or_regression_fail() -> None:
    assert verdict(result(after=report(False)), SIG)[0] == "FAILED"
    assert verdict(result(regression=report(False)), SIG)[0] == "FAILED"
    assert verdict(result(runs=runs(3, 3)), SIG)[0] == "FAILED"


def test_flaky_and_blocked_and_missing_regression() -> None:
    assert verdict(result(runs=runs(2, 0)), SIG)[0] == "FLAKY"
    assert verdict(result(runs=runs(3, 1)), SIG)[0] == "FLAKY"
    assert verdict(result(status="failed", error={"code": "x"}), SIG)[0] == "BLOCKED"
    assert verdict(result(side_effects={"blocking": True}), SIG)[0] == "BLOCKED"
    assert verdict(result(regression=None), SIG)[0] == "INCONCLUSIVE"


def test_hardened_docker_args() -> None:
    args = hardened_run_args(name="n", image="img", network="net", env={"A": "1"}, limits=SandboxLimits(),
                             labels={"ghosttrace.job": "j"})
    joined = " ".join(args)
    for flag in ("--cap-drop ALL", "--read-only", "no-new-privileges:true", "--pids-limit 256", "--memory 768m",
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
