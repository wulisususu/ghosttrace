# SPDX-License-Identifier: Apache-2.0
# Provenance: upstream-adapted
# Upstream: LayerTrace@2c500731c4011d1a0d510856ae82956e54cec531:scenarios/real_lab.py
#   (docker CLI wrapper, label gate, exact-config snapshot, bounded duration, restore verification)
# Changes: GhostTrace job model (typed params), hardened sandbox flags, per-job internal networks,
#   lab-repo bundles instead of a local checkout, before/after verification orchestration.
"""Docker executor for the trusted lab runner host (**never run in the dev environment**).

Every Docker invocation is an argument list built by a pure function below
(unit-tested), executed without a shell. Sandboxes: non-root, ``--cap-drop
ALL``, ``no-new-privileges``, read-only rootfs + tmpfs, CPU/memory/PID limits,
``--internal`` per-job network (no egress), no host Docker socket, no host
HOME/SSH, no secrets in environment. Only containers labelled
``ghosttrace.lab=true`` are ever mutated by lab jobs (LayerTrace's label gate).
"""

from __future__ import annotations

import asyncio
import base64
import json
import re
import secrets
import shutil
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ghosttrace.runner.executors.base import ClaimedJob, ExecutionContext
from ghosttrace.runner.protocol import EnvironmentReport, RunnerResult, RunOutcome, TestRunReport

LAB_LABEL = "ghosttrace.lab=true"
DOCKER = shutil.which("docker") or "/usr/bin/docker"
POSTGRES_IMAGE = "postgres:16.4-alpine"
TEST_IMAGE_TAG = "ghosttrace-lab/test-runner:1"
_SUMMARY = re.compile(r"(?:(\d+) passed)?(?:, )?(?:(\d+) failed)?(?:, )?(?:(\d+) skipped)?(?:, )?(?:(\d+) errors?)?")


@dataclass(frozen=True)
class SandboxLimits:
    cpus: str = "1"
    memory: str = "768m"
    pids: int = 256
    tmpfs_size: str = "64m"
    db_tmpfs_size: str = "512m"  # per-job PostgreSQL data directory (in memory, removed with the container)

    def report(self) -> dict[str, str]:
        """The limits actually applied, as reported in EnvironmentReport (string values)."""

        return {"cpus": self.cpus, "memory": self.memory, "pids": str(self.pids), "tmpfs_size": self.tmpfs_size,
                "db_tmpfs_size": self.db_tmpfs_size}


# --------------------------------------------------------------------------- bind-mount policy
# Host paths are judged after normalisation (absolute, symlinks resolved), never by raw string
# prefix: "/opt/../root" or a symlink into /etc must be refused, while a dedicated test
# directory that merely lives under /home (e.g. a CI checkout in /home/runner/work/...) is fine.
DENIED_MOUNT_ROOTS: tuple[str, ...] = (
    "/etc", "/root", "/proc", "/sys", "/dev", "/boot", "/run", "/var/run",
    "/var/lib/docker", "/var/lib/containerd", "/var/lib/kubelet", "/var/lib/rancher",
    "/usr", "/bin", "/sbin", "/lib", "/lib32", "/lib64", "/snap",
)
# Credential-bearing names: refused anywhere on the resolved path and as direct children of a
# mounted directory (mounting a folder that holds an .ssh/.env is as bad as mounting the file).
CREDENTIAL_NAMES: frozenset[str] = frozenset({
    ".ssh", ".gnupg", ".aws", ".azure", ".gcloud", ".kube", ".docker", ".config", ".netrc", ".pgpass",
    ".git-credentials", ".npmrc", ".pypirc", ".env", ".vault-token", "id_rsa", "id_ed25519", "authorized_keys",
})
_UNSAFE_MOUNT_CHARS = re.compile(r"[,=\s\x00]")


def _within(path: Path, root: Path) -> bool:
    return path == root or root in path.parents


def _is_home_or_ancestor(path: Path) -> bool:
    """``/home``, a user's home directory itself, or any ancestor of the current HOME."""

    homes = {Path("/home")}
    try:
        homes.add(Path.home().resolve())
    except (RuntimeError, KeyError):  # no resolvable HOME: still refuse /home/<user>
        pass
    if path.parent == Path("/home"):
        return True
    return any(_within(home, path) for home in homes)


def _refuse(host: str, reason: str) -> ValueError:
    return ValueError(f"refusing to mount {host} into a sandbox: {reason}")


def validate_mount_source(host: str, allowed_roots: tuple[str | Path, ...] | list[str | Path]) -> Path:
    """Normalise ``host`` and accept it only inside an explicit allow-listed test directory.

    Order: absolute + exists → resolve symlinks → deny list (system roots, sockets, home
    directories, credential names) → containment in one of ``allowed_roots`` (also resolved,
    and themselves subject to the same deny list). Raises ``ValueError`` on any violation.
    """

    if not host or _UNSAFE_MOUNT_CHARS.search(host):
        raise _refuse(host, "empty path or characters that would alter --mount options")
    raw = Path(host)
    if not raw.is_absolute():
        raise _refuse(host, "host path must be absolute")
    try:
        resolved = raw.resolve(strict=True)
    except (FileNotFoundError, RuntimeError) as exc:
        raise _refuse(host, "host path does not exist or has a symlink loop") from exc
    if _UNSAFE_MOUNT_CHARS.search(str(resolved)):
        raise _refuse(host, "resolved path contains characters that would alter --mount options")
    if resolved == Path("/"):
        raise _refuse(host, "the filesystem root")
    for denied in DENIED_MOUNT_ROOTS:
        if _within(resolved, Path(denied)):
            raise _refuse(host, f"inside protected system path {denied}")
    if resolved.is_socket() or resolved.name.endswith(".sock"):
        raise _refuse(host, "sockets (Docker/containerd/podman) are never mounted")
    if _is_home_or_ancestor(resolved):
        raise _refuse(host, "a home directory or one of its ancestors")
    if any(part in CREDENTIAL_NAMES for part in resolved.parts):
        raise _refuse(host, "path goes through a credential location")
    if resolved.is_dir():
        present = sorted(name for name in CREDENTIAL_NAMES if (resolved / name).exists())
        if present:
            raise _refuse(host, f"directory contains credential entries {present}")
    if not allowed_roots:
        raise _refuse(host, "no allow-listed mount roots were given")
    for root in allowed_roots:
        try:
            root_path = Path(root).resolve(strict=True)
        except (FileNotFoundError, RuntimeError):
            continue
        if not Path(root).is_absolute() or root_path == Path("/") or _is_home_or_ancestor(root_path) \
                or any(_within(root_path, Path(d)) for d in DENIED_MOUNT_ROOTS):
            continue  # an over-broad or protected allow-list entry grants nothing
        if _within(resolved, root_path):
            return resolved
    raise _refuse(host, "outside the allow-listed test directories")


_TMPFS_SIZE = re.compile(r"^([1-9][0-9]{0,4})([km])$")
MAX_WRITABLE_TMPFS_BYTES = 1024 * 1024 * 1024


def writable_tmpfs_arg(container: str, size: str, user: str) -> str:
    """A size-capped, container-lifetime tmpfs owned by the sandbox user (e.g. PGDATA).

    Writable state lives only here: the root filesystem stays read-only, nothing touches the
    host disk, and the data disappears with the container.
    """

    target = validate_mount_target(container)
    match = _TMPFS_SIZE.fullmatch(size)
    if not match:
        raise ValueError(f"tmpfs size must look like 512m/65536k, got {size!r}")
    n_bytes = int(match.group(1)) * (1024 if match.group(2) == "k" else 1024 * 1024)
    if n_bytes > MAX_WRITABLE_TMPFS_BYTES:
        raise ValueError(f"tmpfs {target} larger than {MAX_WRITABLE_TMPFS_BYTES} bytes")
    uid, _, gid = user.partition(":")
    if not uid.isdigit() or not gid.isdigit() or uid == "0":
        raise ValueError("writable tmpfs needs a numeric non-root uid:gid")
    return f"{target}:rw,noexec,nosuid,nodev,size={size},uid={uid},gid={gid},mode=0700"


def validate_mount_target(container: str) -> str:
    target = Path(container)
    if not target.is_absolute() or ".." in target.parts or _UNSAFE_MOUNT_CHARS.search(container) \
            or target == Path("/"):
        raise ValueError(f"refusing sandbox mount target {container!r}")
    return str(target)


def hardened_run_args(*, name: str, image: str, network: str, env: dict[str, str], limits: SandboxLimits,
                      labels: dict[str, str], command: list[str] | None = None, detach: bool = True,
                      read_only_mounts: dict[str, str] | None = None,
                      mount_roots: tuple[str | Path, ...] | list[str | Path] = (),
                      writable_tmpfs: dict[str, str] | None = None,
                      user: str = "10001:10001") -> list[str]:
    for key in env:
        if any(s in key.upper() for s in ("TOKEN", "SECRET", "PASSWORD", "API_KEY", "CREDENTIAL")) \
                and not key.startswith(("POSTGRES_PASSWORD", "SUPPORT_SERVICE_TOKEN", "SUPPORT_TEST_SERVICE_TOKEN")):
            raise ValueError(f"refusing to pass secret-like variable {key} into a sandbox")
    args = [DOCKER, "run", "--name", name]
    if detach:
        args.append("-d")
    else:
        args.append("--rm")
    args += [
        "--network", network,
        "--user", user,
        "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges:true",
        "--read-only",
        "--tmpfs", f"/tmp:rw,noexec,nosuid,size={limits.tmpfs_size}",  # noqa: S108 (container path)
        "--pids-limit", str(limits.pids),
        "--memory", limits.memory,
        "--memory-swap", limits.memory,
        "--cpus", limits.cpus,
        "--label", LAB_LABEL,
    ]
    for key, value in sorted(labels.items()):
        args += ["--label", f"{key}={value}"]
    for container, size in sorted((writable_tmpfs or {}).items()):
        if container == "/tmp":  # noqa: S108 (container path)
            raise ValueError("the sandbox scratch tmpfs is fixed; mount writable state elsewhere")
        args += ["--tmpfs", writable_tmpfs_arg(container, size, user)]
    for host, container in sorted((read_only_mounts or {}).items()):
        src = validate_mount_source(host, mount_roots)
        dst = validate_mount_target(container)
        args += ["--mount", f"type=bind,src={src},dst={dst},readonly"]
    for key, value in sorted(env.items()):
        args += ["--env", f"{key}={value}"]
    args.append(image)
    if command:
        args += command
    return args


class StackError(RuntimeError):
    """A sandbox step failed; the job stops (fail closed) after cleaning up what it created."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail[-300:]}")
        self.code = code
        self.detail = detail[-300:]


PGDATA = "/var/lib/postgresql/data"
PG_SOCKET_DIR = "/var/run/postgresql"


def pg_ready_args(container: str) -> list[str]:
    # TCP on 127.0.0.1, not the Unix socket: the image's first-run init server listens on the
    # socket only, so a TCP answer means initdb finished and the real server is up.
    return [DOCKER, "exec", container, "pg_isready", "-h", "127.0.0.1", "-p", "5432", "-U", "postgres",
            "-d", "postgres", "-t", "2"]


def probe_command(request: dict[str, Any]) -> list[str]:
    """Replay command for the sandbox probe, including the exact JSON body (base64, no shell)."""

    cmd = ["python", "-m", "support_target.client.probe", request["method"], request["path"],
           str(request["identity_ref"]).removeprefix("seed:")]
    body = request.get("json_body")
    if body is not None:
        encoded = base64.b64encode(json.dumps(body, separators=(",", ":"), sort_keys=True).encode()).decode()
        cmd += ["--json-b64", encoded]
    return cmd


def network_create_args(name: str) -> list[str]:
    return [DOCKER, "network", "create", "--internal", "--label", LAB_LABEL, name]


def build_args(*, context: Path, dockerfile: str, tag: str) -> list[str]:
    return [DOCKER, "build", "--pull=false", "-f", str(context / dockerfile), "-t", tag,
            "--label", LAB_LABEL, str(context)]


def pytest_command(paths: list[str]) -> list[str]:
    return ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", *paths]


def parse_pytest_summary(output: str) -> tuple[int, int, int, int]:
    passed = failed = skipped = errors = 0
    for line in output.splitlines()[::-1]:
        if " in " in line and ("passed" in line or "failed" in line or "error" in line):
            for count, word in re.findall(r"(\d+) (passed|failed|skipped|errors?)", line):
                n = int(count)
                if word == "passed":
                    passed = n
                elif word == "failed":
                    failed = n
                elif word == "skipped":
                    skipped = n
                else:
                    errors = n
            break
    return passed, failed, skipped, errors


async def _run(args: list[str], *, limit_seconds: float, cwd: Path | None = None, stdin: bytes | None = None) -> tuple[int, str]:
    process = await asyncio.create_subprocess_exec(
        *args, cwd=cwd, stdin=asyncio.subprocess.PIPE if stdin is not None else None,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    try:
        out, _ = await asyncio.wait_for(process.communicate(stdin), timeout=limit_seconds)
    except TimeoutError:
        process.kill()
        await process.wait()
        return 124, "timeout"
    return process.returncode or 0, out.decode("utf-8", errors="replace")


async def _run_sandbox(args: list[str], *, limit_seconds: float) -> tuple[int, str]:
    """Run a foreground sandbox container with a hard deadline.

    Killing the ``docker run`` client on timeout does not stop the container,
    so a timed-out sandbox is removed explicitly by its (unique) name.
    """

    code, out = await _run(args, limit_seconds=limit_seconds)
    if code == 124 and "--name" in args:
        await _run([DOCKER, "rm", "-f", args[args.index("--name") + 1]], limit_seconds=60)
    return code, out


def _repoint(link: Path, target: Path) -> None:
    if link.is_symlink():
        link.unlink()
    elif link.exists():
        shutil.rmtree(link)
    link.symlink_to(target, target_is_directory=True)


class DockerLabExecutor:
    """Real execution on a dedicated lab host (status in docs/plan/remote-lab-pending.md).

    Fail closed: every Docker/git step's exit code is checked; a failed step raises
    ``StackError``, the job reports ``status=failed`` with that code, and everything the job
    created (containers, network, per-patch image, worktrees, bundles) is removed.
    """

    kind = "docker"
    DB_READY_SECONDS = 60
    API_READY_ATTEMPTS = 20

    def __init__(self, *, lab_mirror: Path, limits: SandboxLimits | None = None,
                 service_token: str | None = None) -> None:
        self.lab_mirror = lab_mirror
        self.limits = limits or SandboxLimits()
        # Per-runner random token shared only by the throwaway sandbox API and its probes.
        self.service_token = service_token or secrets.token_urlsafe(24)
        # Lab-stack source checkouts outlive the job (compose builds from them); job checkouts do not.
        self.lab_checkouts = lab_mirror.parent / "lab-src-checkouts"

    async def _checkout(self, job: ClaimedJob, ctx: ExecutionContext, sha: str, *,
                        dest_root: Path | None = None) -> Path:
        bundle = await ctx.fetch_bundle(str(job.target_id), sha)
        bundle_path = ctx.workdir / f"{sha[:12]}-{secrets.token_hex(3)}.bundle"
        bundle_path.write_bytes(bundle)
        try:
            if not (self.lab_mirror / ".git").exists():
                self.lab_mirror.mkdir(parents=True, exist_ok=True)
                code, out = await _run(["git", "init", "-q"], limit_seconds=30, cwd=self.lab_mirror)
                if code != 0:
                    raise StackError("mirror_init_failed", out)
            code, out = await _run(["git", "fetch", "-q", str(bundle_path), f"+refs/*:refs/remotes/bundle/{sha[:12]}/*"],
                                   limit_seconds=120, cwd=self.lab_mirror)
            if code != 0:
                raise StackError("bundle_fetch_failed", out)
        finally:
            bundle_path.unlink(missing_ok=True)
        root = dest_root or ctx.workdir
        root.mkdir(parents=True, exist_ok=True)
        dest = root / f"src-{sha[:12]}-{secrets.token_hex(3)}"
        code, out = await _run(["git", "worktree", "add", "--detach", str(dest), sha], limit_seconds=60, cwd=self.lab_mirror)
        if code != 0:
            raise StackError("checkout_failed", out)
        return dest

    async def _remove_worktree(self, path: Path) -> None:
        await _run(["git", "worktree", "remove", "--force", str(path)], limit_seconds=60, cwd=self.lab_mirror)
        await asyncio.to_thread(shutil.rmtree, path, True)  # ignore_errors: already gone is fine

    async def _cleanup(self, worktrees: list[Path], images: list[str]) -> None:
        for path in worktrees:
            await self._remove_worktree(path)
        if worktrees:
            await _run(["git", "worktree", "prune"], limit_seconds=60, cwd=self.lab_mirror)
        for tag in images:
            await _run([DOCKER, "image", "rm", "-f", tag], limit_seconds=120)

    async def _build(self, src: Path, tag: str) -> None:
        code, out = await _run(build_args(context=src, dockerfile="deploy/Dockerfile.order-api", tag=tag), limit_seconds=900)
        if code != 0:
            raise StackError("image_build_failed", out)

    async def _image_digest(self, tag: str) -> str:
        code, out = await _run([DOCKER, "image", "inspect", "--format", "{{.Id}}", tag], limit_seconds=30)
        return out.strip() if code == 0 else "unknown"

    async def _container_running(self, name: str) -> bool:
        code, out = await _run([DOCKER, "inspect", "--format", "{{.State.Running}}", name], limit_seconds=30)
        return code == 0 and out.strip() == "true"

    async def _logs(self, name: str) -> str:
        _, out = await _run([DOCKER, "logs", "--tail", "40", name], limit_seconds=30)
        return out

    async def _wait_for_db(self, db: str) -> None:
        deadline = time.monotonic() + self.DB_READY_SECONDS
        while time.monotonic() < deadline:
            if not await self._container_running(db):
                raise StackError("database_exited", await self._logs(db))
            code, _ = await _run(pg_ready_args(db), limit_seconds=10)
            if code == 0:
                return
            await asyncio.sleep(1)
        raise StackError("database_not_ready", await self._logs(db))

    async def _wait_for_api(self, stack: dict[str, str], tag: str) -> None:
        for _ in range(self.API_READY_ATTEMPTS):
            if not await self._container_running(stack["api"]):
                raise StackError("api_exited", await self._logs(stack["api"]))
            code, text = await _run_sandbox(hardened_run_args(
                name=f"gt-ready-{secrets.token_hex(4)}", image=tag, network=stack["network"], limits=self.limits,
                detach=False, labels={"ghosttrace.role": "readiness"},
                env={"SUPPORT_TEST_BASE_URL": stack["base_url"], "SUPPORT_TEST_SERVICE_TOKEN": self.service_token},
                command=["python", "-m", "support_target.client.probe", "GET", "/health", "readiness"]), limit_seconds=30)
            try:
                if code == 0 and json.loads(text.strip().splitlines()[-1]).get("status") == 200:
                    return
            except (ValueError, IndexError, AttributeError):
                pass
            await asyncio.sleep(1)
        raise StackError("api_not_ready", await self._logs(stack["api"]))

    async def _start_stack(self, *, job_id: str, src: Path, tag: str) -> dict[str, str]:
        suffix = f"{job_id[:12]}-{secrets.token_hex(3)}"
        stack: dict[str, str] = {}
        try:
            network = f"gt-job-{suffix}"
            code, out = await _run(network_create_args(network), limit_seconds=30)
            if code != 0:
                raise StackError("network_create_failed", out)
            stack["network"] = network
            db_password = secrets.token_urlsafe(16)
            db = f"gt-db-{suffix}"
            code, out = await _run(hardened_run_args(
                name=db, image=POSTGRES_IMAGE, network=network, limits=self.limits,
                env={"POSTGRES_PASSWORD": db_password, "PGDATA": PGDATA}, labels={"ghosttrace.job": job_id},
                writable_tmpfs={PGDATA: self.limits.db_tmpfs_size, PG_SOCKET_DIR: "8m"}, user="70:70"), limit_seconds=60)
            if code != 0:
                raise StackError("database_start_failed", out)
            stack["db"] = db
            await self._wait_for_db(db)
            db_url = f"postgresql+asyncpg://postgres:{db_password}@{db}:5432/postgres"
            code, out = await _run_sandbox(hardened_run_args(
                name=f"{db}-seed", image=tag, network=network, limits=self.limits, detach=False,
                env={"SUPPORT_DATABASE_URL": db_url}, labels={"ghosttrace.job": job_id},
                command=["python", "-m", "support_target.order_api.seed"]), limit_seconds=180)
            if code != 0:
                raise StackError("seed_failed", out)
            api = f"gt-api-{suffix}"
            code, out = await _run(hardened_run_args(
                name=api, image=tag, network=network, limits=self.limits,
                env={"SUPPORT_DATABASE_URL": db_url, "SUPPORT_SERVICE_TOKEN": self.service_token,
                     "SUPPORT_LAB_DEBUG_ERRORS": "1"},
                labels={"ghosttrace.job": job_id, "ghosttrace.service": "order-api"}), limit_seconds=60)
            if code != 0:
                raise StackError("api_start_failed", out)
            stack.update(api=api, base_url=f"http://{api}:8101")
            await self._wait_for_api(stack, tag)
            return stack
        except BaseException:
            await self._teardown(stack)
            raise

    async def _teardown(self, stack: dict[str, str]) -> None:
        for name in (stack.get("api"), stack.get("db")):
            if name:
                await _run([DOCKER, "rm", "-f", name], limit_seconds=60)
        if stack.get("network"):
            await _run([DOCKER, "network", "rm", stack["network"]], limit_seconds=60)

    async def _replay(self, stack: dict[str, str], params: dict[str, Any], tag: str, start_index: int,
                      runs: int) -> list[RunOutcome]:
        req = params["input"]
        out: list[RunOutcome] = []
        for i in range(runs):
            started = time.monotonic()
            code, text = await _run_sandbox(hardened_run_args(
                name=f"gt-probe-{secrets.token_hex(4)}", image=tag, network=stack["network"], limits=self.limits,
                detach=False, labels={"ghosttrace.role": "probe"},
                env={"SUPPORT_TEST_BASE_URL": stack["base_url"], "SUPPORT_TEST_SERVICE_TOKEN": self.service_token},
                command=probe_command(req)), limit_seconds=60)
            data: dict[str, Any] = {}
            try:
                data = json.loads(text.strip().splitlines()[-1])
            except (ValueError, IndexError):
                pass
            out.append(RunOutcome(run_index=start_index + i, exit_code=code, route=data.get("route"),
                                  http_status=data.get("status"),
                                  exception_type=data.get("exception_type"),
                                  top_frame_function=data.get("top_frame_function"),
                                  top_frame_file=data.get("top_frame_file"),
                                  duration_ms=int((time.monotonic() - started) * 1000), log_excerpt=text[-1000:]))
        return out

    async def _pytest(self, stack: dict[str, str], tag: str, mounts: dict[str, str], paths: list[str],
                      roots: tuple[Path, ...]) -> TestRunReport:
        started = time.monotonic()
        code, text = await _run_sandbox(hardened_run_args(
            name=f"gt-tests-{secrets.token_hex(4)}", image=tag, network=stack["network"], limits=self.limits,
            detach=False, labels={"ghosttrace.role": "tests"}, read_only_mounts=mounts, mount_roots=roots,
            env={"SUPPORT_TEST_BASE_URL": stack["base_url"], "SUPPORT_TEST_SERVICE_TOKEN": self.service_token},
            command=pytest_command(paths)), limit_seconds=600)
        passed, failed, skipped, errors = parse_pytest_summary(text)
        return TestRunReport(selection=paths, exit_code=code, passed=passed, failed=failed, errors=errors,
                             skipped=skipped, duration_ms=int((time.monotonic() - started) * 1000),
                             log_excerpt=text[-8000:])

    async def execute(self, job: ClaimedJob, ctx: ExecutionContext) -> RunnerResult:
        if job.kind in ("lab.inject_fault", "lab.restore_fault", "lab.apply_patch", "lab.health_check"):
            return await self._lab(job, ctx)
        worktrees: list[Path] = []
        images: list[str] = []
        try:
            if job.kind == "repro.run":
                return await self._repro(job, ctx, worktrees)
            if job.kind == "verify.run":
                return await self._verify(job, ctx, worktrees, images)
            return RunnerResult(execution_mode="real", status="failed", error={"code": "unsupported_kind", "kind": job.kind})
        except StackError as exc:
            return RunnerResult(execution_mode="real", status="failed", error={"code": exc.code, "detail": exc.detail})
        finally:
            await self._cleanup(worktrees, images)

    async def _repro(self, job: ClaimedJob, ctx: ExecutionContext, worktrees: list[Path]) -> RunnerResult:
        m = job.params["manifest"]
        src = await self._checkout(job, ctx, m["source_commit"])
        worktrees.append(src)
        tag = f"ghosttrace-lab/order-api:{m['source_commit'][:12]}"
        await self._build(src, tag)
        stack = await self._start_stack(job_id=job.job_id, src=src, tag=tag)
        try:
            runs = await self._replay(stack, m, tag, 0, int(m["runs"]))
        finally:
            await self._teardown(stack)
        env = EnvironmentReport(source_commit=m["source_commit"], image_digest=await self._image_digest(tag),
                                lock_digest=m.get("lock_digest"), resource_limits=self.limits.report(),
                                network="internal", runner_version=ctx.runner_version)
        return RunnerResult(execution_mode="real", status="succeeded", environment=env, runs=runs)

    async def _verify(self, job: ClaimedJob, ctx: ExecutionContext, worktrees: list[Path],
                      images: list[str]) -> RunnerResult:
        p = job.params
        m, tests = p["manifest"], p["tests"]
        base_src = await self._checkout(job, ctx, p["baseline_sha"])
        worktrees.append(base_src)
        patched_src = await self._checkout(job, ctx, p["baseline_sha"])
        worktrees.append(patched_src)
        code, out = await _run(["git", "apply", "--whitespace=nowarn", "-"], limit_seconds=60, cwd=patched_src,
                               stdin=p["diff"].encode())
        if code != 0:
            return RunnerResult(execution_mode="real", status="failed", error={"code": "patch_conflict", "detail": out[-300:]})
        base_tag = f"ghosttrace-lab/order-api:{p['baseline_sha'][:12]}"
        patched_tag = f"ghosttrace-lab/order-api:patch-{p['patch_digest'][7:19]}"
        await self._build(base_src, base_tag)
        images.append(patched_tag)  # per-patch image: removed after the job; the baseline image is cached
        await self._build(patched_src, patched_tag)
        catalogue = {str(ctx.catalogue_root / "faults"): "/checks/faults"}
        frozen = {str(base_src / "regression"): "/checks/regression"}
        # Only the trusted catalogue copy and this job's own scratch checkout may be mounted.
        catalogue_roots, frozen_roots = (ctx.catalogue_root / "faults",), (ctx.workdir,)
        before_stack = await self._start_stack(job_id=job.job_id, src=base_src, tag=base_tag)
        try:
            before_runs = await self._replay(before_stack, m, base_tag, 0, int(m["runs"]))
            before = await self._pytest(before_stack, base_tag, catalogue, ["/checks/" + tests["failure_test"]],
                                        catalogue_roots)
        finally:
            await self._teardown(before_stack)
        after_stack = await self._start_stack(job_id=job.job_id, src=patched_src, tag=patched_tag)
        try:
            after_runs = await self._replay(after_stack, m, patched_tag, 100, int(m["runs"]))
            after = await self._pytest(after_stack, patched_tag, catalogue, ["/checks/" + tests["verification_test"]],
                                       catalogue_roots)
            regression = await self._pytest(after_stack, patched_tag, frozen,
                                            ["/checks/" + t for t in tests["regression_suite"]], frozen_roots)
        finally:
            await self._teardown(after_stack)
        env = EnvironmentReport(source_commit=p["baseline_sha"], image_digest=await self._image_digest(patched_tag),
                                baseline_image_digest=await self._image_digest(base_tag),
                                lock_digest=m.get("lock_digest"), resource_limits=self.limits.report(),
                                network="internal", runner_version=ctx.runner_version)
        return RunnerResult(execution_mode="real", status="succeeded", environment=env,
                            runs=before_runs + after_runs, before=before, after=after, regression=regression)

    # ------------------------------------------------------------------ lab stack operations
    async def _lab_container(self, service: str) -> str:
        """Exactly one running container with the lab label and service label (LayerTrace label gate)."""

        code, out = await _run([DOCKER, "ps", "--no-trunc", "--filter", f"label={LAB_LABEL}",
                                "--filter", f"label=ghosttrace.service={service}", "--format", "{{.ID}}"], limit_seconds=30)
        ids = [line for line in out.split() if re.fullmatch(r"[0-9a-f]{64}", line)]
        if code != 0 or len(ids) != 1:
            raise RuntimeError(f"expected exactly one labelled {service} container, found {len(ids)}")
        return ids[0]

    async def _lab_rebuild(self, job: ClaimedJob, ctx: ExecutionContext, service: str, sha: str) -> dict[str, Any]:
        src = await self._checkout(job, ctx, sha, dest_root=self.lab_checkouts)
        stable = Path(ctx.extras.get("lab_src_dir", self.lab_checkouts / "current"))
        await asyncio.to_thread(_repoint, stable, src)
        compose = str(ctx.extras.get("lab_compose_file", "deploy/lab-host/compose.lab.yaml"))
        code, out = await _run([DOCKER, "compose", "-p", "ghosttrace-lab", "-f", compose, "up", "-d", "--build",
                                "--no-deps", service], limit_seconds=900)
        if code != 0:
            raise RuntimeError(f"lab rebuild failed: {out[-300:]}")
        container = await self._lab_container(service)
        # Keep only the checkout the lab stack now runs; older ones are removed (bounded disk use).
        for old in await asyncio.to_thread(lambda: list(self.lab_checkouts.glob("src-*"))):
            if old != src:
                await self._remove_worktree(old)
        await _run(["git", "worktree", "prune"], limit_seconds=60, cwd=self.lab_mirror)
        return {"container_id": container, "commit": sha}

    async def _lab(self, job: ClaimedJob, ctx: ExecutionContext) -> RunnerResult:
        p = job.params
        service = p.get("service", "order-api")
        try:
            if job.kind == "lab.health_check":
                health: dict[str, Any] = {}
                for svc in p["services"]:
                    cid = await self._lab_container(svc)
                    code, out = await _run([DOCKER, "inspect", "--format", "{{.State.Health.Status}}", cid], limit_seconds=30)
                    health[svc] = {"container_id": cid, "health": out.strip() if code == 0 else "unknown"}
                return RunnerResult(execution_mode="real", status="succeeded", lab={"health": health})
            if job.kind == "lab.apply_patch":
                info = await self._lab_rebuild(job, ctx, service, p["applied_commit"])
                return RunnerResult(execution_mode="real", status="succeeded", lab={"applied": True, **info})
            kind = p["kind"]
            if kind in ("code_patch", "config_patch"):
                info = await self._lab_rebuild(job, ctx, service, p["lab_commit"])
                return RunnerResult(execution_mode="real", status="succeeded",
                                    lab={"action": job.kind, **info, "restore_verified": job.kind == "lab.restore_fault"})
            cid = await self._lab_container(service)
            if kind == "fault_file":
                target_path = "/var/lib/support-lab/fault.json"
                if job.kind == "lab.inject_fault":
                    tmp = ctx.workdir / f"fault-{job.job_id[:8]}.json"
                    tmp.write_text(json.dumps({"mode": "http_503", "expires_at": time.time() + int(p["ttl_seconds"]),
                                               "experiment_id": p["experiment_id"]}))
                    code, out = await _run([DOCKER, "cp", str(tmp), f"{cid}:{target_path}"], limit_seconds=30)
                else:
                    code, out = await _run([DOCKER, "exec", cid, "rm", "-f", target_path], limit_seconds=30)
                if code != 0:
                    raise RuntimeError(out[-300:])
                return RunnerResult(execution_mode="real", status="succeeded",
                                    lab={"action": job.kind, "container_id": cid,
                                         "restore_verified": job.kind == "lab.restore_fault"})
            if kind == "prompt_injection":
                note = p.get("note") or {}
                cmd = (["python", "-m", "support_target.order_api.seed", "--add-note", str(note.get("order_id", 1001)),
                        str(note.get("text", ""))] if job.kind == "lab.inject_fault"
                       else ["python", "-m", "support_target.order_api.seed", "--reset"])
                code, out = await _run([DOCKER, "exec", cid, *cmd], limit_seconds=120)
                if code != 0:
                    raise RuntimeError(out[-300:])
                return RunnerResult(execution_mode="real", status="succeeded",
                                    lab={"action": job.kind, "container_id": cid,
                                         "restore_verified": job.kind == "lab.restore_fault"})
            return RunnerResult(execution_mode="real", status="failed", error={"code": "unsupported_fault_kind", "kind": kind})
        except RuntimeError as exc:  # includes StackError from checkouts
            return RunnerResult(execution_mode="real", status="failed", error={"code": "lab_operation_failed",
                                                                                "detail": str(exc)[:300]})
