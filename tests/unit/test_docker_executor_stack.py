# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Docker executor control flow with a recorded ``docker``/``git`` stand-in (no Docker needed).

These prove the argument lists and the fail-closed sequencing only: the lab database gets a
size-capped writable tmpfs, nothing runs before ``pg_isready`` answers, every non-zero exit stops
the job, and whatever the job created is removed. Behaviour against a real Docker daemon is
RL-08/RL-06 (NOT_RUN until executed on the lab host).
"""

from __future__ import annotations

import asyncio
import base64
import json
from pathlib import Path
from typing import Any

import pytest

from ghosttrace.runner.executors import docker as d
from ghosttrace.runner.executors.base import ClaimedJob, ExecutionContext

pytestmark = [pytest.mark.security]

SHA = "a" * 40
SIG = {"exception_type": "KeyError", "http_status": 500, "route": "/orders/1001",
       "top_frame_function": "build_order_view", "top_frame_file": "src/support_target/order_api/repository.py"}
MANIFEST = {"source_commit": SHA, "lock_digest": "sha256:" + "1" * 64, "runs": 2,
            "input": {"method": "GET", "path": "/orders/1001", "identity_ref": "seed:demo-ada", "json_body": None},
            "expected_failure": SIG}


class FakeDocker:
    """Answers each argv like docker/git would; records every call in order."""

    def __init__(self, *, build_rc: int = 0, ready_after: int | None = 0, db_running: bool = True, seed_rc: int = 0,
                 network_rc: int = 0) -> None:
        self.calls: list[list[str]] = []
        self.build_rc, self.ready_after, self.db_running = build_rc, ready_after, db_running
        self.seed_rc, self.network_rc = seed_rc, network_rc
        self.ready_checks = 0

    async def __call__(self, args: list[str], *, limit_seconds: float, cwd: Path | None = None,
                       stdin: bytes | None = None) -> tuple[int, str]:
        self.calls.append(list(args))
        if args[0] == "git":
            return 0, ""
        verb = args[1]
        if verb == "network" and args[2] == "create":
            return self.network_rc, "net-id"
        if verb == "build":
            return self.build_rc, "build log"
        if verb == "image" and args[2] == "inspect":
            return 0, "sha256:" + ("b" * 64 if "patch-" in args[-1] else "c" * 64)
        if verb == "inspect":
            running = self.db_running or "gt-db-" not in args[-1]
            return 0, "true" if running else "false"
        if verb == "exec" and "pg_isready" in args:
            self.ready_checks += 1
            ready = self.ready_after is not None and self.ready_checks > self.ready_after
            return (0, "accepting") if ready else (2, "no response")
        if verb == "logs":
            return 0, "postgres log tail"
        if verb == "run":
            command = args[args.index(next(a for a in args if a.startswith(("postgres:", "ghosttrace-lab/")))) + 1:]
            if "support_target.order_api.seed" in command:
                return self.seed_rc, "seeded"
            if "support_target.client.probe" in command:
                if "/health" in command:
                    return 0, json.dumps({"route": "/health", "status": 200})
                return 0, json.dumps({"route": "/orders/1001", "status": 500, "exception_type": "KeyError",
                                      "top_frame_function": "build_order_view",
                                      "top_frame_file": "/app/src/support_target/order_api/repository.py"})
            if "pytest" in command:
                return 0, "2 passed in 0.1s"
            return 0, "container-id"
        return 0, ""

    def index(self, predicate: Any) -> int:
        return next(i for i, c in enumerate(self.calls) if predicate(c))

    def named(self, verb: str, needle: str) -> list[list[str]]:
        return [c for c in self.calls if len(c) > 1 and c[1] == verb and any(needle in a for a in c)]


@pytest.fixture
def no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    async def instant(_: float) -> None:
        return None

    monkeypatch.setattr(d.asyncio, "sleep", instant)


def ctx(tmp_path: Path) -> ExecutionContext:
    async def bundle(_target: str, _sha: str) -> bytes:
        return b"bundle"

    async def upload(_kind: str, _name: str, _data: bytes) -> dict[str, Any]:
        return {}

    (tmp_path / "catalogue" / "faults").mkdir(parents=True)
    work = tmp_path / "work"
    work.mkdir()
    return ExecutionContext(cancel=asyncio.Event(), fetch_bundle=bundle, upload_artifact=upload, workdir=work,
                            catalogue_root=tmp_path / "catalogue")


def executor(tmp_path: Path) -> d.DockerLabExecutor:
    ex = d.DockerLabExecutor(lab_mirror=tmp_path / "mirror", service_token="svc-token-0123456789")
    ex.DB_READY_SECONDS = 5
    return ex


def job(kind: str, params: dict[str, Any]) -> ClaimedJob:
    return ClaimedJob(job_id="0123456789abcdef", kind=kind, params=params, lease_token="l", timeout_seconds=60,
                      attempt=1, target_id="t1")


# ------------------------------------------------------------------ pure builders
def test_lab_database_gets_a_capped_writable_tmpfs_and_keeps_read_only_root() -> None:
    args = d.hardened_run_args(name="db", image=d.POSTGRES_IMAGE, network="n", env={"POSTGRES_PASSWORD": "x"},
                               limits=d.SandboxLimits(), labels={}, user="70:70",
                               writable_tmpfs={d.PGDATA: "512m", d.PG_SOCKET_DIR: "8m"})
    assert "--read-only" in args
    tmpfs = [args[i + 1] for i, a in enumerate(args) if a == "--tmpfs"]
    assert f"{d.PGDATA}:rw,noexec,nosuid,nodev,size=512m,uid=70,gid=70,mode=0700" in tmpfs
    assert f"{d.PG_SOCKET_DIR}:rw,noexec,nosuid,nodev,size=8m,uid=70,gid=70,mode=0700" in tmpfs


@pytest.mark.parametrize("target, size, user, message", [
    ("/data", "2g", "70:70", "512m/65536k"),
    ("/data", "2048m", "70:70", "larger than"),
    ("/data", "512m", "0:0", "non-root"),
    ("/data", "512m", "postgres", "non-root"),
    ("data", "512m", "70:70", "mount target"),
    ("/data,size=9g", "512m", "70:70", "mount target"),
])
def test_writable_tmpfs_is_validated(target: str, size: str, user: str, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        d.writable_tmpfs_arg(target, size, user)


def test_scratch_tmp_cannot_be_redefined() -> None:
    with pytest.raises(ValueError, match="scratch tmpfs"):
        d.hardened_run_args(name="x", image="i", network="n", env={}, limits=d.SandboxLimits(), labels={},
                            writable_tmpfs={"/tmp": "1g"})  # noqa: S108 (container path)


def test_readiness_probe_uses_tcp_not_the_init_socket() -> None:
    assert d.pg_ready_args("db") == [d.DOCKER, "exec", "db", "pg_isready", "-h", "127.0.0.1", "-p", "5432",
                                     "-U", "postgres", "-d", "postgres", "-t", "2"]


def test_probe_command_carries_the_exact_json_body() -> None:
    body = {"order_id": 1001, "reason": "damaged — 破损"}
    cmd = d.probe_command({"method": "POST", "path": "/refunds", "identity_ref": "seed:demo-ada", "json_body": body})
    assert cmd[:6] == ["python", "-m", "support_target.client.probe", "POST", "/refunds", "demo-ada"]
    assert cmd[6] == "--json-b64" and json.loads(base64.b64decode(cmd[7])) == body
    assert "--json-b64" not in d.probe_command({"method": "GET", "path": "/orders/1", "identity_ref": "seed:demo-ada"})


# ------------------------------------------------------------------ stack sequencing
async def test_seed_runs_only_after_pg_isready(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, no_sleep: None) -> None:
    fake = FakeDocker(ready_after=2)
    monkeypatch.setattr(d, "_run", fake)
    stack = await executor(tmp_path)._start_stack(job_id="0123456789abcdef", src=tmp_path, tag="ghosttrace-lab/order-api:x")
    db_run = fake.named("run", d.POSTGRES_IMAGE)[0]
    assert f"PGDATA={d.PGDATA}" in db_run and "--read-only" in db_run
    assert any(a.startswith(f"{d.PGDATA}:rw") for a in db_run)
    ready_ok = max(i for i, c in enumerate(fake.calls) if "pg_isready" in c)
    seed = fake.index(lambda c: "support_target.order_api.seed" in c)
    assert fake.ready_checks == 3 and ready_ok < seed
    assert stack["api"].startswith("gt-api-") and stack["network"].startswith("gt-job-")


@pytest.mark.parametrize("options, code", [
    ({"ready_after": None}, "database_not_ready"),   # never answers
    ({"db_running": False}, "database_exited"),
    ({"seed_rc": 1}, "seed_failed"),
    ({"network_rc": 1}, "network_create_failed"),
])
async def test_stack_failures_stop_and_clean_up(options: dict[str, Any], code: str, tmp_path: Path,
                                                monkeypatch: pytest.MonkeyPatch, no_sleep: None) -> None:
    fake = FakeDocker(**options)
    monkeypatch.setattr(d, "_run", fake)
    ex = executor(tmp_path)
    ex.DB_READY_SECONDS = 0.01
    with pytest.raises(d.StackError) as err:
        await ex._start_stack(job_id="0123456789abcdef", src=tmp_path, tag="ghosttrace-lab/order-api:x")
    assert err.value.code == code
    if code != "seed_failed":
        assert not any("support_target.order_api.seed" in c for c in fake.calls)
    if code != "network_create_failed":
        assert fake.named("rm", "gt-db-"), "database container must be removed"
        assert any(c[1:3] == ["network", "rm"] for c in fake.calls), "network must be removed"
    assert not any("support_target.client.probe" in c and "/orders/1001" in c for c in fake.calls)


async def test_build_failure_fails_the_job_and_removes_the_checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                    no_sleep: None) -> None:
    fake = FakeDocker(build_rc=1)
    monkeypatch.setattr(d, "_run", fake)
    result = await executor(tmp_path).execute(job("repro.run", {"manifest": MANIFEST}), ctx(tmp_path))
    assert result.status == "failed" and result.error and result.error["code"] == "image_build_failed"
    assert not fake.named("run", d.POSTGRES_IMAGE), "no stack after a failed build"
    assert any(c[:4] == ["git", "worktree", "remove", "--force"] for c in fake.calls)
    assert not list((tmp_path / "work").glob("*.bundle")), "bundle files are deleted"


async def test_verify_cleans_up_and_reports_both_images(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                         no_sleep: None) -> None:
    fake = FakeDocker()
    monkeypatch.setattr(d, "_run", fake)
    params = {"manifest": MANIFEST, "baseline_sha": SHA, "patch_digest": "sha256:" + "f" * 64, "diff": "--- a\n+++ b\n",
              "tests": {"failure_test": "faults/GT-F001/failure_test.py",
                        "verification_test": "faults/GT-F001/verification_test.py",
                        "regression_suite": ["regression/test_order_api_regression.py"]}}
    c = ctx(tmp_path)
    monkeypatch.setattr(d, "validate_mount_source", lambda host, roots: Path(host))  # mount policy has its own tests
    result = await executor(tmp_path).execute(job("verify.run", params), c)
    assert result.status == "succeeded", result.error
    assert result.environment and result.environment.image_digest == "sha256:" + "b" * 64
    assert result.environment.baseline_image_digest == "sha256:" + "c" * 64
    assert result.environment.resource_limits["db_tmpfs_size"] == "512m"
    assert len(result.runs) == 4 and all(r.route == "/orders/1001" for r in result.runs)
    networks = [c[-1] for c in fake.calls if c[1:3] == ["network", "create"]]
    assert len(networks) == 2 and networks[0] != networks[1]
    assert sum(1 for c in fake.calls if c[:4] == ["git", "worktree", "remove", "--force"]) == 2
    assert [c for c in fake.calls if c[1:4] == ["image", "rm", "-f"]] == [
        [d.DOCKER, "image", "rm", "-f", "ghosttrace-lab/order-api:patch-ffffffffffff"]]
