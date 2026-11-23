# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Verified inject / restore in the Docker executor (lab-reliability spec, requirement 1).

A recorded docker/git stand-in answers the argv; each check is shown passing and
failing. ``restore_verified`` must come from the checks, never from the job kind.
Behaviour on the real lab host is recorded in docs/plan/remote-lab-pending.md (RL-07).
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

SHA = "a" * 40
CID = "c" * 64
IMAGE = "sha256:" + "d" * 64
LAB_ENV = "# lab wiring\nSUPPORT_ORDER_API_URL=http://order-api:8101\nSUPPORT_MCP_URL=http://order-mcp:8102/mcp\n"


class Lab:
    """Recorded lab: container state, environment, /health answers and file presence are configurable."""

    def __init__(self, *, health: str = "healthy", running: bool = True, image: str = IMAGE,
                 env: list[str] | None = None, fault_active: list[bool] | None = None, file_present: bool = False,
                 cp_rc: int = 0, accepting: list[bool] | None = None) -> None:
        self.health, self.running, self.image = health, running, image
        self.accepting = list(accepting or [True])  # successive answers of the in-container port probe
        self.env = env if env is not None else ["PATH=/usr/bin", *LAB_ENV.splitlines()[1:]]
        self.fault_active = list(fault_active or [True])
        self.file_present, self.cp_rc = file_present, cp_rc
        self.calls: list[list[str]] = []
        self.copied_mode: int | None = None

    async def __call__(self, args: list[str], *, limit_seconds: float, cwd: Path | None = None,
                       stdin: bytes | None = None) -> tuple[int, str]:
        self.calls.append(list(args))
        if args[0] == "git":
            if args[1:3] == ["worktree", "add"]:
                dest = Path(args[-2])
                (dest / "deploy").mkdir(parents=True, exist_ok=True)
                (dest / "deploy" / "lab.env").write_text(LAB_ENV, encoding="utf-8")
            return 0, ""
        verb = args[1]
        if verb == "compose":
            return 0, "recreated"
        if verb == "ps":
            return 0, CID
        if verb == "image":
            return 0, IMAGE
        if verb == "inspect":
            if "{{json .Config.Env}}" in args:
                return 0, json.dumps(self.env)
            return 0, f"{self.image} 0 {'true' if self.running else 'false'} {self.health}"
        if verb == "cp":
            self.copied_mode = Path(args[2]).stat().st_mode & 0o777 if Path(args[2]).exists() else None
            return self.cp_rc, "" if self.cp_rc == 0 else "cp failed"
        if verb == "exec":
            if "socket" in " ".join(args):
                ok = self.accepting.pop(0) if len(self.accepting) > 1 else self.accepting[0]
                return (0, "") if ok else (1, "ConnectionRefusedError: [Errno 111] Connection refused")
            if "test" in args:
                return (1, "") if self.file_present else (0, "")
            return 0, ""
        if verb == "logs":
            return 0, "log tail"
        if verb == "run":
            if "--body" in args:
                active = self.fault_active.pop(0) if len(self.fault_active) > 1 else self.fault_active[0]
                return 0, json.dumps({"route": "/health", "status": 200,
                                      "body": {"status": "ok", "lab_fault_active": active}})
            if "/health" in args:
                return 0, json.dumps({"route": "/health", "status": 200 if self.health == "healthy" else 503})
        return 0, ""


@pytest.fixture(autouse=True)
def fast(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = [0.0]

    async def sleep(seconds: float) -> None:
        clock[0] += seconds

    monkeypatch.setattr(d.asyncio, "sleep", sleep)
    monkeypatch.setattr(d, "_monotonic", lambda: clock[0])
    monkeypatch.setattr(d, "_repoint", lambda link, target: None)
    if os.name == "nt":
        monkeypatch.setattr(d, "validate_mount_source", lambda host, roots: Path(host))
        monkeypatch.setattr(d, "validate_mount_target", lambda container: container)


def run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lab: Lab, job_kind: str, **params: Any):  # type: ignore[no-untyped-def]
    monkeypatch.setattr(d, "_run", lab)

    async def bundle(_t: str, _s: str) -> bytes:
        return b"bundle"

    async def upload(*_a: Any) -> dict[str, Any]:
        return {}

    (tmp_path / "work").mkdir(exist_ok=True)
    ctx = ExecutionContext(cancel=asyncio.Event(), fetch_bundle=bundle, upload_artifact=upload, workdir=tmp_path / "work",
                           catalogue_root=tmp_path, extras={"lab_service_token": "lab-token-0123456789"})
    job = ClaimedJob(job_id="0123456789abcdef", kind=job_kind, lease_token="l", timeout_seconds=60, attempt=1,
                     target_id="t1", params={"experiment_id": "e1", "scenario_id": "GT-F00x", "ttl_seconds": 180,
                                             **params})
    return asyncio.run(d.DockerLabExecutor(lab_mirror=tmp_path / "mirror").execute(job, ctx))


def names(result: Any) -> dict[str, bool]:
    return {c["name"]: c["ok"] for c in result.lab["checks"]}


# ---------------------------------------------------------------- code fault (GT-F001, order-api)

def test_code_restore_is_verified_by_deploy_and_health(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    r = run(tmp_path, monkeypatch, Lab(), "lab.restore_fault", service="order-api", kind="code_patch", lab_commit=SHA)
    assert r.status == "succeeded" and r.lab["restore_verified"] is True
    assert names(r) == {"deployed": True, "ready": True, "health": True}


def test_code_restore_with_unhealthy_service_is_not_verified(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    r = run(tmp_path, monkeypatch, Lab(health="unhealthy"), "lab.restore_fault", service="order-api",
            kind="code_patch", lab_commit=SHA)
    assert r.status == "failed" and r.lab["restore_verified"] is False
    assert r.error == {"code": "lab_check_failed", "check": "health"} and names(r)["health"] is False


def test_wrong_image_fails_the_deployed_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    r = run(tmp_path, monkeypatch, Lab(image="sha256:" + "e" * 64), "lab.inject_fault", service="order-api",
            kind="code_patch", lab_commit=SHA)
    assert r.status == "failed" and r.error["check"] == "deployed" and list(names(r)) == ["deployed"]


def test_code_inject_does_not_require_health(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    r = run(tmp_path, monkeypatch, Lab(health="unhealthy"), "lab.inject_fault", service="order-api",
            kind="code_patch", lab_commit=SHA)
    assert r.status == "succeeded" and names(r) == {"deployed": True, "ready": True}
    assert r.lab["restore_verified"] is False


# ---------------------------------------------------------------- config fault (GT-F002, order-mcp)

def test_config_inject_checks_the_container_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    r = run(tmp_path, monkeypatch, Lab(health="none"), "lab.inject_fault", service="order-mcp", kind="config_patch",
            lab_commit=SHA)
    assert r.status == "succeeded" and names(r) == {"deployed": True, "config_applied": True, "ready": True}


def test_config_inject_waits_until_the_recreated_service_accepts_connections(tmp_path: Path,
                                                                            monkeypatch: pytest.MonkeyPatch) -> None:
    """GT-F002 run 2: the experiment was "running" while order-mcp was still starting; the first fault chat
    then failed on the lab's own recreate. The inject now succeeds only once the port accepts connections."""

    lab = Lab(health="none", accepting=[False, False, False, True])
    r = run(tmp_path, monkeypatch, lab, "lab.inject_fault", service="order-mcp", kind="config_patch", lab_commit=SHA)
    assert r.status == "succeeded" and names(r)["ready"] is True
    ready = next(c for c in r.lab["checks"] if c["name"] == "ready")
    assert ready["detail"]["port"] == 8102 and ready["detail"]["polls"] == 4
    probes = [a for a in lab.calls if a[1] == "exec" and "socket" in " ".join(a)]
    assert len(probes) == 4 and all(a[2] == CID and a[-1] == "8102" for a in probes)


def test_inject_fails_closed_when_the_service_never_accepts_connections(tmp_path: Path,
                                                                        monkeypatch: pytest.MonkeyPatch) -> None:
    r = run(tmp_path, monkeypatch, Lab(health="none", accepting=[False]), "lab.inject_fault", service="order-mcp",
            kind="config_patch", lab_commit=SHA)
    assert r.status == "failed" and r.error == {"code": "lab_check_failed", "check": "ready"}
    ready = next(c for c in r.lab["checks"] if c["name"] == "ready")
    assert "not accepting connections within 60s" in ready["detail"]["error"]


def test_readiness_needs_a_declared_port(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(d, "LAB_SERVICE_PORTS", {})
    r = run(tmp_path, monkeypatch, Lab(health="none"), "lab.inject_fault", service="order-mcp", kind="config_patch",
            lab_commit=SHA)
    assert r.status == "failed" and r.error["check"] == "ready"


def test_config_not_applied_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    stale = ["SUPPORT_ORDER_API_URL=http://order-api:8199", "SUPPORT_MCP_URL=http://order-mcp:8102/mcp"]
    r = run(tmp_path, monkeypatch, Lab(health="none", env=stale), "lab.restore_fault", service="order-mcp",
            kind="config_patch", lab_commit=SHA)
    assert r.status == "failed" and r.error["check"] == "config_applied" and r.lab["restore_verified"] is False
    check = next(c for c in r.lab["checks"] if c["name"] == "config_applied")
    assert check["detail"]["missing"] == ["SUPPORT_ORDER_API_URL"]


def test_config_restore_needs_a_stable_running_service(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    r = run(tmp_path, monkeypatch, Lab(health="none"), "lab.restore_fault", service="order-mcp", kind="config_patch",
            lab_commit=SHA)
    assert r.status == "succeeded" and r.lab["restore_verified"] is True
    assert names(r) == {"deployed": True, "config_applied": True, "ready": True, "health": True}


# ---------------------------------------------------------------- fault file (GT-F003, order-api)

def test_fault_file_inject_is_confirmed_active(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    lab = Lab(fault_active=[True])
    r = run(tmp_path, monkeypatch, lab, "lab.inject_fault", service="order-api", kind="fault_file")
    assert r.status == "succeeded" and names(r) == {"fault_written": True, "fault_active": True}
    if os.name == "posix":  # Windows chmod only toggles the read-only bit
        assert lab.copied_mode == 0o644  # readable by the service user, not only by the runner


def test_fault_file_that_the_service_does_not_see_fails_the_inject(tmp_path: Path,
                                                                   monkeypatch: pytest.MonkeyPatch) -> None:
    r = run(tmp_path, monkeypatch, Lab(fault_active=[False]), "lab.inject_fault", service="order-api",
            kind="fault_file")
    assert r.status == "failed" and r.error == {"code": "lab_check_failed", "check": "fault_active"}


def test_fault_file_copy_failure_fails_the_inject(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    r = run(tmp_path, monkeypatch, Lab(cp_rc=1), "lab.inject_fault", service="order-api", kind="fault_file")
    assert r.status == "failed" and r.error["check"] == "fault_written" and list(names(r)) == ["fault_written"]


def test_fault_file_restore_is_verified(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    r = run(tmp_path, monkeypatch, Lab(fault_active=[False]), "lab.restore_fault", service="order-api",
            kind="fault_file")
    assert r.status == "succeeded" and r.lab["restore_verified"] is True
    assert names(r) == {"fault_removed": True, "fault_file_absent": True, "fault_inactive": True}


@pytest.mark.parametrize(("lab", "check"), [
    (Lab(file_present=True, fault_active=[False]), "fault_file_absent"),
    (Lab(fault_active=[True]), "fault_inactive"),
])
def test_fault_file_restore_fails_closed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lab: Lab, check: str) -> None:
    r = run(tmp_path, monkeypatch, lab, "lab.restore_fault", service="order-api", kind="fault_file")
    assert r.status == "failed" and r.lab["restore_verified"] is False and r.error["check"] == check


def test_lab_rebuild_always_recreates_the_container(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Found on the lab host (RL-15): an identical tree under another image id was not recreated."""
    lab = Lab()
    run(tmp_path, monkeypatch, lab, "lab.restore_fault", service="order-api", kind="code_patch", lab_commit=SHA)
    [compose] = [c for c in lab.calls if c[0] != "git" and c[1] == "compose"]
    assert "--force-recreate" in compose and compose[-1] == "order-api"
