# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Apply-to-lab acceptance in the Docker executor (ADR-0014) with a recorded docker/git stand-in.

Proves the sequencing only: deployed → health_verified → business_recovered, fail closed at the
first stage that does not hold, failure evidence uploaded, and the approved baseline redeployed.
Behaviour against a real lab stack is RL-13 (NOT_RUN until executed on the lab host).
"""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Any

import pytest

from ghosttrace.runner.executors import docker as d
from ghosttrace.runner.executors.base import ClaimedJob, ExecutionContext

pytestmark = [pytest.mark.security]

APPLIED, BASELINE = "a" * 40, "b" * 40
CID = "c" * 64
IMAGE = "sha256:" + "d" * 64
SPEC = {"health_timeout_seconds": 30, "stability_seconds": 6, "replay_runs": 2,
        "tests": {"failure_test": "faults/GT-F001/failure_test.py", "verification_test": "faults/GT-F001/verification_test.py",
                  "regression_suite": ["regression/test_order_api_regression.py"]},
        "manifest": {"input": {"method": "GET", "path": "/orders/1001", "identity_ref": "seed:demo-ada", "json_body": None}}}


class FakeLab:
    """Answers docker/git argv for the lab stack; health, tests and replays are configurable per commit."""

    def __init__(self, tmp: Path, *, health: dict[str, str] | None = None, image: str = IMAGE, pytest_ok: bool = True,
                 replay_status: int = 200, running: bool = True) -> None:
        self.tmp, self.calls = tmp, []
        self.health = health or {APPLIED: "healthy", BASELINE: "healthy"}
        self.image, self.pytest_ok, self.replay_status, self.running = image, pytest_ok, replay_status, running
        self.current: str | None = None

    async def __call__(self, args: list[str], *, limit_seconds: float, cwd: Path | None = None,
                       stdin: bytes | None = None) -> tuple[int, str]:
        self.calls.append(list(args))
        if args[0] == "git":
            if args[1:3] == ["worktree", "add"]:
                self.current = args[-1]
                (Path(args[-2]) / "regression").mkdir(parents=True, exist_ok=True)
            return 0, ""
        verb = args[1]
        if verb == "compose":
            return 0, "recreated"
        if verb == "ps":
            return 0, CID
        if verb == "image":
            return 0, IMAGE
        if verb == "inspect":
            return 0, f"{self.image} 0 {'true' if self.running else 'false'} {self.health[str(self.current)]}"
        if verb == "logs":
            return 0, "order-api log tail"
        if verb == "run":
            if "pytest" in args:
                return (0, "3 passed in 0.2s") if self.pytest_ok else (1, "1 failed, 2 passed in 0.2s")
            if "/health" in args:
                return 0, json.dumps({"route": "/health", "status": 200})
            return 0, json.dumps({"route": "/orders/1001", "status": self.replay_status})
        return 0, ""

    def composed(self) -> list[str]:
        """Commits deployed with `docker compose up`, in order."""

        out, last = [], None
        for c in self.calls:
            if c[0] == "git" and c[1:3] == ["worktree", "add"]:
                last = c[-1]
            if c[0] != "git" and c[1] == "compose":
                out.append(last)
        return out


@pytest.fixture(autouse=True)
def fake_host(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    clock = [0.0]

    async def sleep(seconds: float) -> None:
        clock[0] += seconds

    monkeypatch.setattr(d.asyncio, "sleep", sleep)
    monkeypatch.setattr(d, "_monotonic", lambda: clock[0])
    monkeypatch.setattr(d, "_repoint", lambda link, target: None)  # no symlinks needed
    if os.name == "nt":  # the mount policy refuses Windows temp dirs (under HOME); it has its own tests
        monkeypatch.setattr(d, "validate_mount_source", lambda host, roots: Path(host))
        monkeypatch.setattr(d, "validate_mount_target", lambda container: container)
    return clock


def setup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lab: FakeLab, *, token: str = "lab-token-0123456789"):  # type: ignore[no-untyped-def]
    monkeypatch.setattr(d, "_run", lab)
    uploads: list[tuple[str, str, bytes]] = []

    async def bundle(_target: str, _sha: str) -> bytes:
        return b"bundle"

    async def upload(kind: str, name: str, data: bytes) -> dict[str, Any]:
        uploads.append((kind, name, data))
        return {}

    (tmp_path / "catalogue" / "faults").mkdir(parents=True)
    (tmp_path / "work").mkdir()
    ctx = ExecutionContext(cancel=asyncio.Event(), fetch_bundle=bundle, upload_artifact=upload, workdir=tmp_path / "work",
                           catalogue_root=tmp_path / "catalogue",
                           extras={"lab_network": "ghosttrace-lab_lab-internal", "lab_service_token": token})
    job = ClaimedJob(job_id="0123456789abcdef", kind="lab.apply_patch", lease_token="l", timeout_seconds=60, attempt=1,
                     target_id="t1", params={"service": "order-api", "applied_commit": APPLIED, "baseline_sha": BASELINE,
                                             "acceptance": SPEC})
    return d.DockerLabExecutor(lab_mirror=tmp_path / "mirror"), job, ctx, uploads


async def test_all_three_stages_pass(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    lab = FakeLab(tmp_path)
    ex, job, ctx, uploads = setup(tmp_path, monkeypatch, lab)
    result = await ex.execute(job, ctx)
    assert result.status == "succeeded" and result.execution_mode == "real" and result.acceptance is not None
    assert [(s.stage, s.ok) for s in result.acceptance.stages] == [
        ("deployed", True), ("health_verified", True), ("business_recovered", True)]
    business = result.acceptance.stages[2]
    assert [t.passed for t in business.tests] == [3, 3] and [r.http_status for r in business.runs] == [200, 200]
    assert lab.composed() == [APPLIED] and uploads == []  # no recovery, no failure evidence
    runs = [c for c in lab.calls if c[0] != "git" and c[1] == "run"]
    assert all("ghosttrace-lab_lab-internal" in c and "--read-only" in c and "--cap-drop" in c for c in runs)
    assert all("SUPPORT_TEST_SERVICE_TOKEN=lab-token-0123456789" in c for c in runs)


async def test_running_but_unhealthy_fails_health_and_redeploys_baseline(tmp_path: Path,
                                                                         monkeypatch: pytest.MonkeyPatch) -> None:
    lab = FakeLab(tmp_path, health={APPLIED: "unhealthy", BASELINE: "healthy"})
    ex, job, ctx, uploads = setup(tmp_path, monkeypatch, lab)
    result = await ex.execute(job, ctx)
    assert result.status == "failed" and result.error == {"code": "health_verified_failed", "stage": "health_verified",
                                                          "recovered": True}
    report = result.acceptance
    assert report is not None and [(s.stage, s.ok) for s in report.stages] == [("deployed", True), ("health_verified", False)]
    assert "unhealthy" in str(report.stages[1].error) and report.stages[1].evidence_sha256
    assert report.recovery is not None and report.recovery.ok and report.recovery.commit == BASELINE
    assert lab.composed() == [APPLIED, BASELINE]
    assert not any("pytest" in c for c in lab.calls)  # business checks never ran on an unhealthy service
    [(kind, name, data)] = uploads
    assert kind == "lab_acceptance" and json.loads(data)["failed_stage"] == "health_verified"
    assert "order-api log tail" in json.loads(data)["container_log_tail"]


async def test_business_failure_fails_closed_and_recovers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    lab = FakeLab(tmp_path, pytest_ok=False, replay_status=500)
    ex, job, ctx, uploads = setup(tmp_path, monkeypatch, lab)
    result = await ex.execute(job, ctx)
    report = result.acceptance
    assert result.status == "failed" and report is not None and report.failed_stage() == "business_recovered"
    error = str(report.stages[2].error)
    assert "verification tests failed" in error and "2/2 replays" in error
    assert report.recovery is not None and report.recovery.ok and lab.composed() == [APPLIED, BASELINE]


async def test_wrong_image_is_not_deployed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    lab = FakeLab(tmp_path, image="sha256:" + "e" * 64)
    ex, job, ctx, _ = setup(tmp_path, monkeypatch, lab)
    result = await ex.execute(job, ctx)
    report = result.acceptance
    assert report is not None and [(s.stage, s.ok) for s in report.stages] == [("deployed", False)]
    assert report.recovery is not None and report.recovery.ok is False  # baseline shows the same mismatch


async def test_failed_recovery_is_reported(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    lab = FakeLab(tmp_path, health={APPLIED: "unhealthy", BASELINE: "unhealthy"})
    ex, job, ctx, _ = setup(tmp_path, monkeypatch, lab)
    result = await ex.execute(job, ctx)
    assert result.error is not None and result.error["recovered"] is False
    assert result.acceptance is not None and result.acceptance.recovery is not None
    assert "unhealthy" in str(result.acceptance.recovery.error)


async def test_missing_lab_token_fails_the_business_stage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    lab = FakeLab(tmp_path)
    ex, job, ctx, _ = setup(tmp_path, monkeypatch, lab, token="")
    result = await ex.execute(job, ctx)
    assert result.acceptance is not None and result.acceptance.failed_stage() in ("health_verified", "business_recovered")
    assert result.status == "failed"


async def test_service_without_healthcheck_needs_a_stable_window(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                 fake_host: list[float]) -> None:
    lab = FakeLab(tmp_path, health={APPLIED: "none", BASELINE: "none"})
    ex, job, ctx, _ = setup(tmp_path, monkeypatch, lab)
    job.params["service"] = "order-mcp"
    result = await ex.execute(job, ctx)
    health = result.acceptance.stages[1] if result.acceptance else None
    assert health is not None and health.ok and health.detail["method"] == "stable_running"
    assert health.detail["polls"] >= 3  # 6 s stability window at 2 s polls
