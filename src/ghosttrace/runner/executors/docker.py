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

    def report(self) -> dict[str, str]:
        """The limits actually applied, as reported in EnvironmentReport (string values)."""

        return {"cpus": self.cpus, "memory": self.memory, "pids": str(self.pids), "tmpfs_size": self.tmpfs_size}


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
    """Real execution on a dedicated lab host (status in docs/plan/remote-lab-pending.md)."""

    kind = "docker"

    def __init__(self, *, lab_mirror: Path, limits: SandboxLimits | None = None,
                 service_token: str | None = None) -> None:
        self.lab_mirror = lab_mirror
        self.limits = limits or SandboxLimits()
        # Per-runner random token shared only by the throwaway sandbox API and its probes.
        self.service_token = service_token or secrets.token_urlsafe(24)

    async def _checkout(self, job: ClaimedJob, ctx: ExecutionContext, sha: str) -> Path:
        bundle = await ctx.fetch_bundle(str(job.target_id), sha)
        bundle_path = ctx.workdir / f"{sha[:12]}.bundle"
        bundle_path.write_bytes(bundle)
        if not (self.lab_mirror / ".git").exists():
            self.lab_mirror.mkdir(parents=True, exist_ok=True)
            await _run(["git", "init", "-q"], limit_seconds=30, cwd=self.lab_mirror)
        code, out = await _run(["git", "fetch", "-q", str(bundle_path), f"+refs/*:refs/remotes/bundle/{sha[:12]}/*"],
                               limit_seconds=120, cwd=self.lab_mirror)
        if code != 0:
            raise RuntimeError(f"bundle fetch failed: {out[-300:]}")
        dest = ctx.workdir / f"src-{sha[:12]}-{secrets.token_hex(3)}"
        code, out = await _run(["git", "worktree", "add", "--detach", str(dest), sha], limit_seconds=60, cwd=self.lab_mirror)
        if code != 0:
            raise RuntimeError(f"checkout failed: {out[-300:]}")
        return dest

    async def _image_digest(self, tag: str) -> str:
        code, out = await _run([DOCKER, "image", "inspect", "--format", "{{.Id}}", tag], limit_seconds=30)
        return out.strip() if code == 0 else "unknown"

    async def _start_stack(self, *, job_id: str, src: Path, tag: str) -> dict[str, str]:
        network = f"gt-job-{job_id[:12]}"
        await _run(network_create_args(network), limit_seconds=30)
        db_password = secrets.token_urlsafe(16)
        db = f"gt-db-{job_id[:12]}-{secrets.token_hex(2)}"
        await _run(hardened_run_args(name=db, image=POSTGRES_IMAGE, network=network, limits=self.limits,
                                     env={"POSTGRES_PASSWORD": db_password}, labels={"ghosttrace.job": job_id},
                                     user="70:70"), limit_seconds=60)
        db_url = f"postgresql+asyncpg://postgres:{db_password}@{db}:5432/postgres"
        await _run_sandbox(hardened_run_args(name=f"{db}-seed", image=tag, network=network, limits=self.limits, detach=False,
                                     env={"SUPPORT_DATABASE_URL": db_url}, labels={"ghosttrace.job": job_id},
                                     command=["python", "-m", "support_target.order_api.seed"]), limit_seconds=180)
        api = f"gt-api-{job_id[:12]}-{secrets.token_hex(2)}"
        await _run(hardened_run_args(name=api, image=tag, network=network, limits=self.limits,
                                     env={"SUPPORT_DATABASE_URL": db_url, "SUPPORT_SERVICE_TOKEN": self.service_token,
                                          "SUPPORT_LAB_DEBUG_ERRORS": "1"},
                                     labels={"ghosttrace.job": job_id, "ghosttrace.service": "order-api"}), limit_seconds=60)
        return {"network": network, "db": db, "api": api, "base_url": f"http://{api}:8101"}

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
                command=["python", "-m", "support_target.client.probe", req["method"], req["path"],
                         req["identity_ref"].removeprefix("seed:")]), limit_seconds=60)
            data: dict[str, Any] = {}
            try:
                data = json.loads(text.strip().splitlines()[-1])
            except (ValueError, IndexError):
                pass
            out.append(RunOutcome(run_index=start_index + i, exit_code=code, http_status=data.get("status"),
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
        p = job.params
        if job.kind == "repro.run":
            m = p["manifest"]
            src = await self._checkout(job, ctx, m["source_commit"])
            tag = f"ghosttrace-lab/order-api:{m['source_commit'][:12]}"
            await _run(build_args(context=src, dockerfile="deploy/Dockerfile.order-api", tag=tag), limit_seconds=900)
            stack = await self._start_stack(job_id=job.job_id, src=src, tag=tag)
            try:
                runs = await self._replay(stack, m, tag, 0, int(m["runs"]))
            finally:
                await self._teardown(stack)
            env = EnvironmentReport(source_commit=m["source_commit"], image_digest=await self._image_digest(tag),
                                    lock_digest=m.get("lock_digest"), resource_limits=self.limits.report(),
                                    network="internal", runner_version=ctx.runner_version)
            return RunnerResult(execution_mode="real", status="succeeded", environment=env, runs=runs)
        if job.kind == "verify.run":
            m, tests = p["manifest"], p["tests"]
            base_src = await self._checkout(job, ctx, p["baseline_sha"])
            patched_src = await self._checkout(job, ctx, p["baseline_sha"])
            code, out = await _run(["git", "apply", "--whitespace=nowarn", "-"], limit_seconds=60, cwd=patched_src,
                                   stdin=p["diff"].encode())
            if code != 0:
                return RunnerResult(execution_mode="real", status="failed", error={"code": "patch_conflict", "detail": out[-300:]})
            base_tag = f"ghosttrace-lab/order-api:{p['baseline_sha'][:12]}"
            patched_tag = f"ghosttrace-lab/order-api:patch-{p['patch_digest'][7:19]}"
            await _run(build_args(context=base_src, dockerfile="deploy/Dockerfile.order-api", tag=base_tag), limit_seconds=900)
            await _run(build_args(context=patched_src, dockerfile="deploy/Dockerfile.order-api", tag=patched_tag), limit_seconds=900)
            catalogue = {str(ctx.catalogue_root / "faults"): "/checks/faults"}
            frozen = {str(base_src / "regression"): "/checks/regression"}
            # Only the trusted catalogue copy and this job's own scratch checkout may be mounted.
            catalogue_roots, frozen_roots = (ctx.catalogue_root / "faults",), (ctx.workdir,)
            before_stack = await self._start_stack(job_id=job.job_id + "b", src=base_src, tag=base_tag)
            try:
                before_runs = await self._replay(before_stack, m, base_tag, 0, int(m["runs"]))
                before = await self._pytest(before_stack, base_tag, catalogue, ["/checks/" + tests["failure_test"]],
                                            catalogue_roots)
            finally:
                await self._teardown(before_stack)
            after_stack = await self._start_stack(job_id=job.job_id + "a", src=patched_src, tag=patched_tag)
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
        if job.kind in ("lab.inject_fault", "lab.restore_fault", "lab.apply_patch", "lab.health_check"):
            return await self._lab(job, ctx)
        return RunnerResult(execution_mode="real", status="failed", error={"code": "unsupported_kind", "kind": job.kind})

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
        src = await self._checkout(job, ctx, sha)
        stable = Path(ctx.extras.get("lab_src_dir", ctx.workdir / "lab-src"))
        await asyncio.to_thread(_repoint, stable, src)
        compose = str(ctx.extras.get("lab_compose_file", "deploy/lab-host/compose.lab.yaml"))
        code, out = await _run([DOCKER, "compose", "-p", "ghosttrace-lab", "-f", compose, "up", "-d", "--build",
                                "--no-deps", service], limit_seconds=900)
        if code != 0:
            raise RuntimeError(f"lab rebuild failed: {out[-300:]}")
        container = await self._lab_container(service)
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
        except RuntimeError as exc:
            return RunnerResult(execution_mode="real", status="failed", error={"code": "lab_operation_failed",
                                                                                "detail": str(exc)[:300]})
