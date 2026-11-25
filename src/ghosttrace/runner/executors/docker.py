# SPDX-License-Identifier: Apache-2.0
# Provenance: upstream-adapted
# Upstream: LayerTrace@2c500731c4011d1a0d510856ae82956e54cec531:scenarios/real_lab.py
#   (docker CLI wrapper, label gate, exact-config snapshot, bounded duration, restore verification)
# Changes: GhostTrace job model (typed params), hardened sandbox flags, per-job internal networks,
#   lab-repo bundles instead of a local checkout, before/after verification orchestration,
#   staged apply-to-lab acceptance with automatic baseline recovery (ADR-0014).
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
import contextlib
import hashlib
import json
import re
import secrets
import shutil
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ghosttrace.runner.executors.base import ClaimedJob, ExecutionContext
from ghosttrace.runner.protocol import (
    MAX_RECOVERY_TOOLS,
    MAX_RUNS_PER_TOOL,
    RECOVERY_REPLAY_BUDGET_SECONDS,
    EnvironmentReport,
    LabAcceptanceReport,
    McpToolCallSpec,
    RecoveryReport,
    RunnerResult,
    RunOutcome,
    StageReport,
    TestRunReport,
)

LAB_LABEL = "ghosttrace.lab=true"
# compose.lab.yaml image names and the order API address inside the lab network (ADR-0014).
LAB_SERVICE_IMAGE = "ghosttrace-lab/{service}:current"
LAB_PROBE_IMAGE = "ghosttrace-lab/order-api:current"
LAB_ORDER_API_URL = "http://order-api:8101"
# The port each recreated lab service listens on inside its container (compose.lab.yaml / deploy/lab.env).
LAB_SERVICE_PORTS = {"order-api": 8101, "order-mcp": 8102, "support-agent": 8103}
LAB_READY_TIMEOUT_SECONDS = 60
_ACCEPTS = "import socket,sys; socket.create_connection(('127.0.0.1', int(sys.argv[1])), 2).close()"
LAB_ORDER_MCP_URL = "http://order-mcp:8102/mcp"
MCP_COMMAND = ["python", "-c", "from support_target.order_mcp.server import main; main()"]
DOCKER = shutil.which("docker") or "/usr/bin/docker"
POSTGRES_IMAGE = "postgres:16.4-alpine@sha256:5660c2cbfea50c7a9127d17dc4e48543eedd3d7a41a595a2dfa572471e37e64c"
TEST_IMAGE_TAG = "ghosttrace-lab/test-runner:1"
_SUMMARY = re.compile(r"(?:(\d+) passed)?(?:, )?(?:(\d+) failed)?(?:, )?(?:(\d+) skipped)?(?:, )?(?:(\d+) errors?)?")


@dataclass(frozen=True)
class SandboxLimits:
    cpus: str = "1"
    memory: str = "768m"
    pids: int = 256
    # RLIMIT_NPROC (tasks per host UID). Fork-bomb guard that also holds on kernels without the
    # cgroup ``pids`` controller, where Docker silently discards --pids-limit (e.g. the RK3588
    # BSP kernel, CONFIG_CGROUP_PIDS unset). Weaker than pids: the count is shared by every
    # container running as the same UID on the host (sandboxes and the lab stack, uid 10001).
    nproc: int = 512
    tmpfs_size: str = "64m"
    db_tmpfs_size: str = "512m"  # per-job PostgreSQL data directory (in memory, removed with the container)

    def report(self) -> dict[str, str]:
        """The limits requested on every sandbox, as reported in EnvironmentReport (string values).

        Whether the daemon can enforce ``pids`` is reported separately in the signed host facts
        (``docker info`` ``PidsLimit``).
        """

        return {"cpus": self.cpus, "memory": self.memory, "pids": str(self.pids), "nproc": str(self.nproc),
                "tmpfs_size": self.tmpfs_size, "db_tmpfs_size": self.db_tmpfs_size}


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
                      user: str = "10001:10001", aliases: tuple[str, ...] = ()) -> list[str]:
    for key in env:
        if any(s in key.upper() for s in ("TOKEN", "SECRET", "PASSWORD", "API_KEY", "CREDENTIAL")) \
                and not key.startswith(("POSTGRES_PASSWORD", "SUPPORT_SERVICE_TOKEN", "SUPPORT_TEST_SERVICE_TOKEN")):
            raise ValueError(f"refusing to pass secret-like variable {key} into a sandbox")
    args = [DOCKER, "run", "--name", name]
    if detach:
        args.append("-d")
    else:
        args.append("--rm")
    args += ["--network", network]
    for alias in aliases:
        if not re.fullmatch(r"[a-z][a-z0-9\-]{0,62}", alias):
            raise ValueError(f"invalid network alias {alias!r}")
        args += ["--network-alias", alias]
    args += [
        "--user", user,
        "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges:true",
        "--read-only",
        "--tmpfs", f"/tmp:rw,noexec,nosuid,size={limits.tmpfs_size}",  # noqa: S108 (container path)
        "--pids-limit", str(limits.pids),
        "--ulimit", f"nproc={limits.nproc}:{limits.nproc}",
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

    if request.get("kind") == "mcp_tool":  # spec mcp-config-repair: call the tool through MCP
        args = base64.b64encode(json.dumps(request.get("arguments") or {}, separators=(",", ":"),
                                           sort_keys=True).encode()).decode()
        return ["python", "-m", "support_target.client.mcp_probe", request["tool"],
                str(request["identity_ref"]).removeprefix("seed:"), "--args-b64", args]
    cmd = ["python", "-m", "support_target.client.probe", request["method"], request["path"],
           str(request["identity_ref"]).removeprefix("seed:")]
    body = request.get("json_body")
    if body is not None:
        encoded = base64.b64encode(json.dumps(body, separators=(",", ":"), sort_keys=True).encode()).decode()
        cmd += ["--json-b64", encoded]
    return cmd


def lab_env_vars(text: str) -> dict[str, str]:
    """``SUPPORT_*`` settings of a checked-out ``deploy/lab.env`` (the configuration under test).

    Only plain ``KEY=VALUE`` lines with an upper-case ``SUPPORT_`` key; secret-like keys are refused
    later by ``hardened_run_args`` anyway.
    """

    out: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        if re.fullmatch(r"SUPPORT_[A-Z0-9_]{1,60}", key.strip()) and "\0" not in value and len(value) <= 500:
            out[key.strip()] = value.strip()
    return out


def is_mcp(manifest: dict[str, Any]) -> bool:
    return (manifest.get("input") or {}).get("kind") == "mcp_tool"


def recovery_calls(recovery: dict[str, Any], *, primary: dict[str, Any] | None) -> tuple[list[dict[str, Any]], list[str]]:
    """The incident's other failed tools to replay, re-validated on the runner (spec mcp-recovery-evidence).

    Each call must still be a valid ``McpToolCallSpec``; more than ``MAX_RECOVERY_TOOLS`` is refused,
    not truncated, and the reproduction's own tool is not replayed twice.
    """

    raw = recovery.get("calls") or []
    if not isinstance(raw, list):
        return [], ["recovery calls are malformed"]
    if len(raw) > MAX_RECOVERY_TOOLS:
        return [], [f"{len(raw)} recovery tool calls exceed the limit of {MAX_RECOVERY_TOOLS}"]
    out: list[dict[str, Any]] = []
    problems: list[str] = []
    for item in raw:
        try:
            call = McpToolCallSpec.model_validate(item).model_dump()
        except ValueError as exc:
            problems.append(f"recovery tool call refused: {str(exc)[:200]}")
            continue
        if primary is not None and call["tool"] == primary.get("tool"):
            continue
        if all(c["tool"] != call["tool"] for c in out):
            out.append(call)
    return out, problems


def tool_verdict(tool: str, runs: list[RunOutcome], *, source: str) -> dict[str, Any]:
    """One failed tool's recovery: every replay exit 0, on ``mcp:<tool>``, with no error class."""

    route = f"mcp:{tool}"
    bad = [r for r in runs if r.route != route or r.exception_type or r.exit_code != 0]
    return {"tool": tool, "route": route, "source": source, "runs": len(runs), "failed": len(bad),
            "ok": bool(runs) and not bad}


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


def _monotonic() -> float:
    return time.monotonic()  # patchable clock for the health wait (tests)


def _ms(started: float) -> int:
    return int((_monotonic() - started) * 1000)


# Health window for restore checks (a restore must leave a healthy service; same stages as apply).
LAB_CHECK_HEALTH = {"health_timeout_seconds": 120, "stability_seconds": 10}


def _check(name: str, ok: bool, detail: dict[str, Any]) -> dict[str, Any]:
    return {"name": name, "ok": bool(ok), "detail": detail}


def _checked_result(job: ClaimedJob, checks: list[dict[str, Any]], info: dict[str, Any]) -> RunnerResult:
    """Fail closed: success (and ``restore_verified``) only when every check of the live lab held."""

    ok = bool(checks) and all(c["ok"] for c in checks)
    lab = {"action": job.kind, **info, "checks": checks,
           "restore_verified": ok and job.kind == "lab.restore_fault"}
    if ok:
        return RunnerResult(execution_mode="real", status="succeeded", lab=lab)
    failed = next(c["name"] for c in checks if not c["ok"])
    return RunnerResult(execution_mode="real", status="failed", lab=lab,
                        error={"code": "lab_check_failed", "check": failed})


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

    async def _wait_for_mcp(self, stack: dict[str, str]) -> None:
        for _ in range(self.API_READY_ATTEMPTS):
            if not await self._container_running(stack["mcp"]):
                raise StackError("mcp_exited", await self._logs(stack["mcp"]))
            code, _ = await _run([DOCKER, "exec", stack["mcp"], "python", "-c",
                                  "import socket; socket.create_connection(('127.0.0.1', 8102), 2).close()"],
                                 limit_seconds=15)
            if code == 0:
                return
            await asyncio.sleep(1)
        raise StackError("mcp_not_ready", await self._logs(stack["mcp"]))

    async def _start_mcp(self, stack: dict[str, str], *, job_id: str, src: Path, tag: str) -> None:
        """The MCP server from the same image, configured by the checkout's ``deploy/lab.env``."""

        lab_env = src / "deploy" / "lab.env"
        if lab_env.is_symlink() or not lab_env.is_file():
            raise StackError("lab_env_missing", "deploy/lab.env is missing from the checkout")
        mcp = stack["api"].replace("gt-api-", "gt-mcp-")
        env = {**lab_env_vars(lab_env.read_text(encoding="utf-8")),
               "SUPPORT_SERVICE_TOKEN": self.service_token, "SUPPORT_MCP_URL": f"http://{mcp}:8102/mcp",
               "SUPPORT_SENTINEL_DIR": "/tmp/sentinels", "SUPPORT_WORKLOAD_STATE_DIR": "/tmp/workload"}  # noqa: S108
        code, out = await _run(hardened_run_args(
            name=mcp, image=tag, network=stack["network"], limits=self.limits, env=env, command=MCP_COMMAND,
            labels={"ghosttrace.job": job_id, "ghosttrace.service": "order-mcp"}), limit_seconds=60)
        if code != 0:
            raise StackError("mcp_start_failed", out)
        stack.update(mcp=mcp, mcp_url=f"http://{mcp}:8102/mcp")
        await self._wait_for_mcp(stack)

    async def _start_stack(self, *, job_id: str, src: Path, tag: str, mcp: bool = False) -> dict[str, str]:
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
                labels={"ghosttrace.job": job_id, "ghosttrace.service": "order-api"},
                # The configuration under test names the Order API by its lab service name.
                aliases=("order-api",) if mcp else ()), limit_seconds=60)
            if code != 0:
                raise StackError("api_start_failed", out)
            stack.update(api=api, base_url=f"http://{api}:8101")
            await self._wait_for_api(stack, tag)
            if mcp:
                await self._start_mcp(stack, job_id=job_id, src=src, tag=tag)
            return stack
        except BaseException:
            await self._teardown(stack)
            raise

    async def _teardown(self, stack: dict[str, str]) -> None:
        for name in (stack.get("mcp"), stack.get("api"), stack.get("db")):
            if name:
                await _run([DOCKER, "rm", "-f", name], limit_seconds=60)
        if stack.get("network"):
            await _run([DOCKER, "network", "rm", stack["network"]], limit_seconds=60)

    async def _replay(self, stack: dict[str, str], params: dict[str, Any], tag: str, start_index: int,
                      runs: int, *, token: str | None = None) -> list[RunOutcome]:
        req = params["input"]
        out: list[RunOutcome] = []
        for i in range(runs):
            started = time.monotonic()
            code, text = await _run_sandbox(hardened_run_args(
                name=f"gt-probe-{secrets.token_hex(4)}", image=tag, network=stack["network"], limits=self.limits,
                detach=False, labels={"ghosttrace.role": "probe"},
                env={"SUPPORT_TEST_BASE_URL": stack["base_url"],
                     "SUPPORT_TEST_SERVICE_TOKEN": token if token is not None else self.service_token,
                     **({"SUPPORT_TEST_MCP_URL": stack["mcp_url"]} if stack.get("mcp_url") else {})},
                command=probe_command(req)), limit_seconds=60)
            data: dict[str, Any] = {}
            try:
                data = json.loads(text.strip().splitlines()[-1])
            except (ValueError, IndexError):
                pass
            if req.get("kind") == "mcp_tool" and not data:
                data = {"route": f"mcp:{req['tool']}", "error_class": "probe_failed"}
            out.append(RunOutcome(run_index=start_index + i, exit_code=code, route=data.get("route"),
                                  http_status=data.get("status"),
                                  exception_type=data.get("exception_type") or data.get("error_class"),
                                  top_frame_function=data.get("top_frame_function"),
                                  top_frame_file=data.get("top_frame_file"),
                                  duration_ms=int((time.monotonic() - started) * 1000), log_excerpt=text[-1000:]))
        return out

    async def _pytest(self, stack: dict[str, str], tag: str, mounts: dict[str, str], paths: list[str],
                      roots: tuple[Path, ...], *, token: str | None = None,
                      config: tuple[Path, Path] | None = None) -> TestRunReport:
        """``config`` = (checkout ``deploy/`` dir, its allowed root): tests read that ``lab.env``."""

        started = time.monotonic()
        env = {"SUPPORT_TEST_BASE_URL": stack["base_url"],
               "SUPPORT_TEST_SERVICE_TOKEN": token if token is not None else self.service_token}
        if config is not None:
            mounts = {**mounts, str(config[0]): "/checks/deploy"}
            roots = (*roots, config[1])
            env["SUPPORT_LAB_ENV_FILE"] = "/checks/deploy/lab.env"
        code, text = await _run_sandbox(hardened_run_args(
            name=f"gt-tests-{secrets.token_hex(4)}", image=tag, network=stack["network"], limits=self.limits,
            detach=False, labels={"ghosttrace.role": "tests"}, read_only_mounts=mounts, mount_roots=roots,
            env=env, command=pytest_command(paths)), limit_seconds=600)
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
        stack = await self._start_stack(job_id=job.job_id, src=src, tag=tag, mcp=is_mcp(m))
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
        mcp = is_mcp(m)
        before_cfg = (base_src / "deploy", ctx.workdir) if mcp else None
        after_cfg = (patched_src / "deploy", ctx.workdir) if mcp else None
        before_stack = await self._start_stack(job_id=job.job_id, src=base_src, tag=base_tag, mcp=mcp)
        try:
            before_runs = await self._replay(before_stack, m, base_tag, 0, int(m["runs"]))
            before = await self._pytest(before_stack, base_tag, catalogue, ["/checks/" + tests["failure_test"]],
                                        catalogue_roots, config=before_cfg)
        finally:
            await self._teardown(before_stack)
        after_stack = await self._start_stack(job_id=job.job_id, src=patched_src, tag=patched_tag, mcp=mcp)
        try:
            after_runs = await self._replay(after_stack, m, patched_tag, 100, int(m["runs"]))
            after = await self._pytest(after_stack, patched_tag, catalogue, ["/checks/" + tests["verification_test"]],
                                       catalogue_roots, config=after_cfg)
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

    async def _lab_rebuild_at(self, job: ClaimedJob, ctx: ExecutionContext, service: str,
                              sha: str) -> tuple[dict[str, Any], Path]:
        """Rebuild and restart one lab service from ``sha``; returns its info and the checkout it runs."""

        src = await self._checkout(job, ctx, sha, dest_root=self.lab_checkouts)
        stable = Path(ctx.extras.get("lab_src_dir", self.lab_checkouts / "current"))
        await asyncio.to_thread(_repoint, stable, src)
        compose = str(ctx.extras.get("lab_compose_file", "deploy/lab-host/compose.lab.yaml"))
        # --force-recreate: the container must run the image just tagged for this commit. Without it compose
        # kept a container built from an identical tree under another image id (found on the lab host, RL-15).
        code, out = await _run([DOCKER, "compose", "-p", "ghosttrace-lab", "-f", compose, "up", "-d", "--build",
                                "--force-recreate", "--no-deps", service], limit_seconds=900)
        if code != 0:
            raise RuntimeError(f"lab rebuild failed: {out[-300:]}")
        container = await self._lab_container(service)
        # Keep only the checkout the lab stack now runs; older ones are removed (bounded disk use).
        for old in await asyncio.to_thread(lambda: list(self.lab_checkouts.glob("src-*"))):
            if old != src:
                await self._remove_worktree(old)
        await _run(["git", "worktree", "prune"], limit_seconds=60, cwd=self.lab_mirror)
        return {"container_id": container, "commit": sha}, src

    # ------------------------------------------------------------------ apply-to-lab acceptance (ADR-0014)
    async def host_claims(self) -> dict[str, Any]:
        """Docker daemon facts signed into every manifest (self-reported, ADR-0015)."""

        code, out = await _run([DOCKER, "info", "--format", "{{json .}}"], limit_seconds=30)
        if code != 0:
            return {"docker_info": "unavailable"}
        try:
            info = json.loads(out.strip().splitlines()[-1])
        except (ValueError, IndexError):
            return {"docker_info": "unparseable"}
        keys = ("ID", "ServerVersion", "OperatingSystem", "KernelVersion", "Architecture", "CgroupVersion",
                "SecurityOptions", "PidsLimit", "CpuCfsQuota", "MemoryLimit")
        return {"docker": {k: info.get(k) for k in keys}, "sandbox_limits": self.limits.report()}

    async def _container_state(self, cid: str) -> dict[str, Any]:
        code, out = await _run([DOCKER, "inspect", "--format",
                                "{{.Image}} {{.RestartCount}} {{.State.Running}} "
                                "{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}", cid], limit_seconds=30)
        parts = out.split()
        if code != 0 or len(parts) != 4:
            return {"image": None, "restart_count": None, "running": False, "health": "unknown"}
        return {"image": parts[0], "restart_count": int(parts[1]) if parts[1].isdigit() else None,
                "running": parts[2] == "true", "health": parts[3]}

    async def _lab_deployed(self, job: ClaimedJob, ctx: ExecutionContext, service: str,
                            sha: str) -> tuple[StageReport, str | None, Path | None]:
        """Stage 1: the service was rebuilt from ``sha`` and its one labelled container runs that image."""

        started = _monotonic()
        try:
            info, src = await self._lab_rebuild_at(job, ctx, service, sha)
        except RuntimeError as exc:  # includes StackError
            return StageReport(stage="deployed", ok=False, duration_ms=_ms(started), error=str(exc)[:500],
                               detail={"commit": sha}), None, None
        cid = str(info["container_id"])
        expected = await self._image_digest(LAB_SERVICE_IMAGE.format(service=service))
        state = await self._container_state(cid)
        ok = bool(state["running"]) and expected != "unknown" and state["image"] == expected
        return StageReport(stage="deployed", ok=ok, duration_ms=_ms(started),
                           detail={"commit": sha, "container_id": cid, "image_id": state["image"],
                                   "built_image_id": expected, "running": state["running"]},
                           error=None if ok else "the running container is not the image built from this commit"), cid, src

    async def _lab_healthy(self, service: str, cid: str, spec: dict[str, Any], network: str,
                           token: str) -> StageReport:
        """Stage 2: Docker reports healthy (or, without a healthcheck, a stable running container),
        and for order-api its /health endpoint answers 200 from inside the lab network."""

        started = _monotonic()
        deadline = started + int(spec.get("health_timeout_seconds", 120))
        stability = int(spec.get("stability_seconds", 10))
        polls = 0
        first = await self._container_state(cid)
        stable_since: float | None = None
        docker_ok = False
        state = first
        while _monotonic() < deadline:
            polls += 1
            state = await self._container_state(cid)
            if not state["running"]:
                return StageReport(stage="health_verified", ok=False, duration_ms=_ms(started),
                                   detail={"polls": polls, **state}, error="container is not running: "
                                   + (await self._logs(cid))[-400:])
            if state["health"] == "healthy":
                docker_ok = True
                break
            if state["health"] == "none":
                if state["restart_count"] != first["restart_count"]:
                    first, stable_since = state, None  # restarted: the stability window starts again
                if stable_since is None:
                    stable_since = _monotonic()
                if _monotonic() - stable_since >= stability:
                    docker_ok = True
                    break
            await asyncio.sleep(2)
        detail: dict[str, Any] = {"polls": polls, "docker_health": state["health"], "restart_count": state["restart_count"],
                                  "method": "docker_healthcheck" if state["health"] != "none" else "stable_running"}
        if not docker_ok:
            return StageReport(stage="health_verified", ok=False, duration_ms=_ms(started), detail=detail,
                               error=f"not healthy within {spec.get('health_timeout_seconds', 120)}s "
                                     f"(docker health: {state['health']})")
        if service == "order-api":
            code, text = await _run_sandbox(hardened_run_args(
                name=f"gt-health-{secrets.token_hex(4)}", image=LAB_PROBE_IMAGE, network=network, limits=self.limits,
                detach=False, labels={"ghosttrace.role": "lab-health"},
                env={"SUPPORT_TEST_BASE_URL": LAB_ORDER_API_URL, "SUPPORT_TEST_SERVICE_TOKEN": token},
                command=["python", "-m", "support_target.client.probe", "GET", "/health", "readiness"]), limit_seconds=30)
            status = None
            try:
                status = json.loads(text.strip().splitlines()[-1]).get("status")
            except (ValueError, IndexError, AttributeError):
                pass
            detail["http_status"] = status
            if code != 0 or status != 200:
                return StageReport(stage="health_verified", ok=False, duration_ms=_ms(started), detail=detail,
                                   error=f"GET /health answered {status} (exit {code})")
        return StageReport(stage="health_verified", ok=True, duration_ms=_ms(started), detail=detail)

    async def _lab_business(self, ctx: ExecutionContext, spec: dict[str, Any], src: Path, network: str,
                            token: str) -> StageReport:
        """Stage 3: the target task works on the live lab — the verification test, the frozen
        regression suite and replays of the request that failed, all against the deployed service."""

        started = _monotonic()
        if not token:
            return StageReport(stage="business_recovered", ok=False, duration_ms=_ms(started),
                               error="GHOSTTRACE_LAB_SERVICE_TOKEN is not configured; business checks cannot run")
        tests = spec["tests"]
        manifest = spec.get("manifest")
        mcp = isinstance(manifest, dict) and is_mcp(manifest)
        recovery = spec.get("recovery") or {}
        calls, call_problems = recovery_calls(recovery, primary=manifest["input"] if mcp and isinstance(manifest, dict) else None)
        stack = {"network": network, "base_url": LAB_ORDER_API_URL,
                 **({"mcp_url": LAB_ORDER_MCP_URL} if mcp or calls else {})}
        catalogue = {str(ctx.catalogue_root / "faults"): "/checks/faults"}
        frozen = {str(src / "regression"): "/checks/regression"}
        verification = await self._pytest(stack, LAB_PROBE_IMAGE, catalogue, ["/checks/" + tests["verification_test"]],
                                          (ctx.catalogue_root / "faults",), token=token,
                                          config=(src / "deploy", self.lab_checkouts) if mcp else None)
        regression = await self._pytest(stack, LAB_PROBE_IMAGE, frozen, ["/checks/" + t for t in tests["regression_suite"]],
                                        (self.lab_checkouts,), token=token)
        runs: list[RunOutcome] = []
        per_run = max(1, min(int(spec.get("replay_runs", 3)), MAX_RUNS_PER_TOOL))
        if manifest:
            runs = await self._replay(stack, manifest, LAB_PROBE_IMAGE, 0, per_run, token=token)
        primary = list(runs)
        problems = [f"{name} tests failed (exit {r.exit_code}, {r.failed} failed, {r.errors} errors)"
                    for name, r in (("verification", verification), ("regression", regression))
                    if r.exit_code != 0 or r.failed or r.errors or not r.passed]
        problems += call_problems
        tools: list[dict[str, Any]] = []
        if manifest and mcp:
            tools.append(tool_verdict(manifest["input"]["tool"], primary, source="reproduction"))
        replays_started = _monotonic()
        for n, call in enumerate(calls):  # every other failed tool of the incident (spec mcp-recovery-evidence)
            if _monotonic() - replays_started > RECOVERY_REPLAY_BUDGET_SECONDS:
                tools.append(tool_verdict(call["tool"], [], source="incident_alerts"))  # not run → not recovered
                problems.append(f"tool replay budget of {RECOVERY_REPLAY_BUDGET_SECONDS}s used up; mcp:{call['tool']} not replayed")
                continue
            extra = await self._replay(stack, {"input": call}, LAB_PROBE_IMAGE, 200 + 10 * n, per_run, token=token)
            runs += extra
            tools.append(tool_verdict(call["tool"], extra, source="incident_alerts"))
        problems += [f"{t['failed']}/{t['runs']} replays of the tool call {t['route']} still fail"
                     for t in tools if not t["ok"]]
        if manifest and not mcp:
            path = manifest["input"]["path"]
            bad = [r for r in primary if r.route != path or r.exception_type or r.http_status is None
                   or not 200 <= r.http_status < 400]
            if bad:
                problems.append(f"{len(bad)}/{len(primary)} replays of {manifest['input']['method']} {path} still fail")
        elif not manifest:
            problems.append("no replayable request from the verification; the failing task was not re-run")
        return StageReport(stage="business_recovered", ok=not problems, duration_ms=_ms(started),
                           tests=[verification, regression], runs=runs, error="; ".join(problems)[:2000] or None,
                           detail={"base_url": LAB_ORDER_MCP_URL if mcp else LAB_ORDER_API_URL, "replays": len(runs),
                                   "tools": tools, "unproven": list(recovery.get("unproven") or [])[:20]})

    async def _lab_recover(self, job: ClaimedJob, ctx: ExecutionContext, service: str, baseline: str,
                           spec: dict[str, Any], network: str, token: str) -> RecoveryReport:
        """Redeploy the approved baseline (the state before this apply) and check it is healthy again."""

        deployed, cid, _src = await self._lab_deployed(job, ctx, service, baseline)
        stages = [deployed]
        if deployed.ok and cid:
            stages.append(await self._lab_healthy(service, cid, spec, network, token))
        ok = all(s.ok for s in stages) and len(stages) == 2
        return RecoveryReport(attempted=True, ok=ok, commit=baseline, stages=stages,
                              error=None if ok else next((s.error for s in stages if not s.ok), "recovery incomplete"))

    async def _lab_apply(self, job: ClaimedJob, ctx: ExecutionContext) -> RunnerResult:
        p = job.params
        service, spec = p["service"], p["acceptance"]
        network = str(ctx.extras.get("lab_network", "ghosttrace-lab_lab-internal"))
        token = str(ctx.extras.get("lab_service_token") or "")
        deployed, cid, src = await self._lab_deployed(job, ctx, service, p["applied_commit"])
        stages = [deployed]
        if deployed.ok and cid and src:
            health = await self._lab_healthy(service, cid, spec, network, token)
            stages.append(health)
            if health.ok:
                try:
                    stages.append(await self._lab_business(ctx, spec, src, network, token))
                except (ValueError, RuntimeError) as exc:  # e.g. a refused test mount: fail the stage, still recover
                    stages.append(StageReport(stage="business_recovered", ok=False, error=str(exc)[:500]))
        report = LabAcceptanceReport(service=service, commit=p["applied_commit"], stages=stages)
        failed = report.failed_stage()
        if failed is None:
            return RunnerResult(execution_mode="real", status="succeeded", acceptance=report,
                                lab={"applied": True, "container_id": cid, "commit": p["applied_commit"]})
        # Keep the failure evidence (stage reports + container log tail) before touching the lab again.
        logs = await self._logs(cid) if cid else ""
        evidence = json.dumps({"failed_stage": failed, "stages": [s.model_dump(mode="json") for s in stages],
                               "container_log_tail": logs[-4000:]}, sort_keys=True).encode()
        sha = hashlib.sha256(evidence).hexdigest()
        with contextlib.suppress(Exception):  # an upload failure must not prevent the recovery
            await ctx.upload_artifact("lab_acceptance", f"lab-acceptance-{failed}.json", evidence)
        stages = [s.model_copy(update={"evidence_sha256": [sha]}) if not s.ok else s for s in stages]
        recovery = await self._lab_recover(job, ctx, service, p["baseline_sha"], spec, network, token)
        report = LabAcceptanceReport(service=service, commit=p["applied_commit"], stages=stages, recovery=recovery)
        return RunnerResult(execution_mode="real", status="failed", acceptance=report,
                            error={"code": f"{failed}_failed", "stage": failed, "recovered": recovery.ok})

    # ------------------------------------------------------------------ verified inject / restore
    # A fault operation reports success only after checks of the live lab hold; ``restore_verified``
    # is the result of those checks, never the job kind (lab-reliability spec, requirement 1).

    async def _health_body(self, network: str, token: str) -> tuple[int | None, dict[str, Any]]:
        """``GET /health`` of the live order-api from inside the lab network: status and allow-listed body."""

        code, text = await _run_sandbox(hardened_run_args(
            name=f"gt-check-{secrets.token_hex(4)}", image=LAB_PROBE_IMAGE, network=network, limits=self.limits,
            detach=False, labels={"ghosttrace.role": "lab-check"},
            env={"SUPPORT_TEST_BASE_URL": LAB_ORDER_API_URL, "SUPPORT_TEST_SERVICE_TOKEN": token},
            command=["python", "-m", "support_target.client.probe", "GET", "/health", "readiness", "--body"]),
            limit_seconds=30)
        try:
            data = json.loads(text.strip().splitlines()[-1])
        except (ValueError, IndexError):
            return None, {"exit_code": code, "output": text[-300:]}
        return (data.get("status") if code == 0 else None), dict(data.get("body") or {})

    async def _accepting(self, service: str, cid: str) -> dict[str, Any]:
        """The recreated service accepts TCP connections on its own port, probed inside its container.

        Readiness only, never business health (a fault may break /health or a dependency on purpose):
        GT-F002 run 2's first fault chat reached order-mcp while the recreated process was still starting,
        so the agent failed on the lab's own recreate, not on the injected fault. Fails closed on a stopped
        container, an undeclared port or the timeout.
        """

        port = LAB_SERVICE_PORTS.get(service)
        if port is None:
            return _check("ready", False, {"error": f"no readiness port declared for {service}"})
        started = _monotonic()
        polls, last = 0, ""
        while _monotonic() - started < LAB_READY_TIMEOUT_SECONDS:
            polls += 1
            state = await self._container_state(cid)
            if not state["running"]:
                return _check("ready", False, {"port": port, "polls": polls, "error": "container is not running: "
                                               + (await self._logs(cid))[-400:]})
            code, out = await _run([DOCKER, "exec", cid, "python", "-c", _ACCEPTS, str(port)], limit_seconds=15)
            if code == 0:
                return _check("ready", True, {"port": port, "polls": polls, "waited_ms": _ms(started)})
            last = out.strip()[-200:]
            await asyncio.sleep(1)
        return _check("ready", False, {"port": port, "polls": polls, "waited_ms": _ms(started),
                                       "error": f"not accepting connections within {LAB_READY_TIMEOUT_SECONDS}s: {last}"})

    async def _config_applied(self, cid: str, src: Path) -> dict[str, Any]:
        """Every ``KEY=VALUE`` of the deployed checkout's ``deploy/lab.env`` is in the container's environment."""

        wanted = [line.strip() for line in (src / "deploy" / "lab.env").read_text(encoding="utf-8").splitlines()
                  if line.strip() and not line.lstrip().startswith("#") and "=" in line]
        code, out = await _run([DOCKER, "inspect", "--format", "{{json .Config.Env}}", cid], limit_seconds=30)
        try:
            env = set(json.loads(out.strip())) if code == 0 else set()
        except ValueError:
            env = set()
        missing = [w.split("=", 1)[0] for w in wanted if w not in env]
        return _check("config_applied", bool(wanted) and not missing, {"keys": len(wanted), "missing": missing})

    async def _lab_code_fault(self, job: ClaimedJob, ctx: ExecutionContext, service: str, kind: str,
                              sha: str) -> RunnerResult:
        restore = job.kind == "lab.restore_fault"
        network = str(ctx.extras.get("lab_network", "ghosttrace-lab_lab-internal"))
        token = str(ctx.extras.get("lab_service_token") or "")
        deployed, cid, src = await self._lab_deployed(job, ctx, service, sha)
        checks = [_check("deployed", deployed.ok, {**deployed.detail, "error": deployed.error})]
        if deployed.ok and cid and src:
            if kind == "config_patch":
                checks.append(await self._config_applied(cid, src))
            checks.append(await self._accepting(service, cid))  # inject and restore: no "running" before it listens
            if restore:
                health = await self._lab_healthy(service, cid, LAB_CHECK_HEALTH, network, token)
                checks.append(_check("health", health.ok, {**health.detail, "error": health.error}))
        return _checked_result(job, checks, {"container_id": cid, "commit": sha})

    async def _lab_fault_file(self, job: ClaimedJob, ctx: ExecutionContext, cid: str) -> RunnerResult:
        p = job.params
        network = str(ctx.extras.get("lab_network", "ghosttrace-lab_lab-internal"))
        token = str(ctx.extras.get("lab_service_token") or "")
        target_path = "/var/lib/support-lab/fault.json"
        checks: list[dict[str, Any]] = []
        if job.kind == "lab.inject_fault":
            tmp = ctx.workdir / f"fault-{job.job_id[:8]}.json"
            tmp.write_text(json.dumps({"mode": "http_503", "expires_at": time.time() + int(p["ttl_seconds"]),
                                       "experiment_id": p["experiment_id"]}))
            tmp.chmod(0o644)  # docker cp keeps the mode; the service runs as 10001, not as the runner
            code, out = await _run([DOCKER, "cp", str(tmp), f"{cid}:{target_path}"], limit_seconds=30)
            tmp.unlink(missing_ok=True)
            checks.append(_check("fault_written", code == 0, {"output": out[-300:]}))
            if code == 0:
                status, body = await self._health_body(network, token)
                checks.append(_check("fault_active", status == 200 and body.get("lab_fault_active") is True,
                                     {"http_status": status, **body}))
        else:
            code, out = await _run([DOCKER, "exec", cid, "rm", "-f", target_path], limit_seconds=30)
            checks.append(_check("fault_removed", code == 0, {"output": out[-300:]}))
            gone, _ = await _run([DOCKER, "exec", cid, "test", "!", "-e", target_path], limit_seconds=30)
            checks.append(_check("fault_file_absent", gone == 0, {"path": target_path}))
            status, body = await self._health_body(network, token)
            checks.append(_check("fault_inactive", status == 200 and body.get("lab_fault_active") is False,
                                 {"http_status": status, **body}))
        return _checked_result(job, checks, {"container_id": cid})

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
                return await self._lab_apply(job, ctx)
            kind = p["kind"]
            if kind in ("code_patch", "config_patch"):
                return await self._lab_code_fault(job, ctx, service, kind, p["lab_commit"])
            cid = await self._lab_container(service)
            if kind == "fault_file":
                return await self._lab_fault_file(job, ctx, cid)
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
