# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Sandbox harness pieces that can be checked without Docker.

The Docker subprocess layer is replaced by a recorder; these tests prove the
argument lists and the timeout clean-up logic only. Real sandbox behaviour is
RL-08 (NOT_RUN until executed on a lab host).
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from ghosttrace.runner.executors import docker as docker_executor

pytestmark = [pytest.mark.security]

ROOT = Path(__file__).resolve().parents[2]


def _load_attack_script():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location("sandbox_attack_tests", ROOT / "scripts" / "sandbox_attack_tests.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def test_timed_out_sandbox_is_removed(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []

    async def fake_run(args: list[str], *, limit_seconds: float, **_: object) -> tuple[int, str]:
        calls.append(args)
        return (124, "timeout") if args[1] == "run" else (0, "")

    monkeypatch.setattr(docker_executor, "_run", fake_run)
    args = docker_executor.hardened_run_args(name="gt-tests-abcd", image="img", network="net", env={},
                                             limits=docker_executor.SandboxLimits(), labels={}, detach=False)
    code, _ = await docker_executor._run_sandbox(args, limit_seconds=1)
    assert code == 124
    assert calls[-1] == [docker_executor.DOCKER, "rm", "-f", "gt-tests-abcd"]


async def test_finished_sandbox_needs_no_cleanup(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []

    async def fake_run(args: list[str], *, limit_seconds: float, **_: object) -> tuple[int, str]:
        calls.append(args)
        return 0, "1 passed in 0.1s"

    monkeypatch.setattr(docker_executor, "_run", fake_run)
    await docker_executor._run_sandbox(["docker", "run", "--name", "x", "img"], limit_seconds=1)
    assert len(calls) == 1


def test_attack_plan_uses_the_production_sandbox_flags() -> None:
    script = _load_attack_script()
    steps = script.plan("t1")
    suite = " ".join(steps["suite"][0])
    for flag in ("--cap-drop ALL", "--read-only", "no-new-privileges:true", "--pids-limit 256",
                 "--ulimit nproc=512:512", "--network gt-attack-t1",
                 "--user 10001:10001", "--label ghosttrace.lab=true", "readonly"):
        assert flag in suite
    assert "docker.sock" not in suite and "--privileged" not in suite
    assert steps["setup"][0][-1] == "gt-attack-t1" and "--internal" in steps["setup"][0]
    assert steps["cleanup"][-1] == [docker_executor.DOCKER, "network", "rm", "gt-attack-t1"]


def test_attack_script_never_runs_docker_without_execute(capsys: pytest.CaptureFixture[str]) -> None:
    script = _load_attack_script()
    assert script.main([]) == 2
    assert "NOT_RUN" in capsys.readouterr().out
