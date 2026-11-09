# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Remote lab runner agent (``ghosttrace-runner``).

Pull model: register (registration secret → scoped credential; a docker runner
also signs the enrollment challenge with its node key) → loop
{heartbeat, claim, execute with per-job lease heartbeats, report — real results
with a signed evidence manifest (ADR-0015)}. Network
failures back off and retry; completion is retried with the same lease token
(idempotent on the server). A lost lease abandons the job without reporting.
Cancellation requested by an operator is observed via job heartbeats.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import logging
import os
import random
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from ghosttrace.runner import attestation
from ghosttrace.runner.executors.base import ClaimedJob, ExecutionContext, JobExecutor
from ghosttrace.runner.protocol import RunnerResult

logger = logging.getLogger("ghosttrace.runner")
RUNNER_VERSION = "ghosttrace-runner/0.1.0"


@dataclass
class RunnerConfig:
    api_base: str
    name: str
    capabilities: list[str]
    registration_secret: str | None = None
    credential: str | None = None
    allowed_targets: list[str] = field(default_factory=list)
    poll_seconds: float = 2.0
    max_backoff_seconds: float = 60.0
    catalogue_root: Path = Path(".")
    workdir: Path = Path(tempfile.gettempdir()) / "ghosttrace-runner"
    extras: dict[str, Any] = field(default_factory=dict)
    # ADR-0015: Ed25519 node key (PEM, 0600). Required for docker executors; created on first start.
    identity_key: Path | None = None


class LeaseLostError(RuntimeError):
    pass


def _runner_id_from_credential(credential: str | None) -> str | None:
    parts = (credential or "").split("_", 2)
    if len(parts) != 3 or parts[0] != "gtr" or len(parts[1]) != 32:
        return None
    return f"{parts[1][:8]}-{parts[1][8:12]}-{parts[1][12:16]}-{parts[1][16:20]}-{parts[1][20:]}"


class RunnerAgent:
    def __init__(self, config: RunnerConfig, executor: JobExecutor, *,
                 transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.config = config
        self.executor = executor
        self.transport = transport
        self.credential = config.credential
        self.runner_id = _runner_id_from_credential(config.credential)
        self.lease_seconds = 60
        self._backoff = 1.0
        self.identity = attestation.load_or_create_identity(config.identity_key) if config.identity_key else None
        if executor.kind == "docker" and self.identity is None:
            raise RuntimeError("a docker runner needs a node identity key (--identity-key, ADR-0015)")

    def _client(self, auth: bool = True) -> httpx.AsyncClient:
        headers = {"Authorization": f"Bearer {self.credential}"} if auth and self.credential else {}
        return httpx.AsyncClient(base_url=self.config.api_base, headers=headers, timeout=30, transport=self.transport)

    async def register(self) -> dict[str, Any]:
        if not self.config.registration_secret:
            raise RuntimeError("no credential and no registration secret configured")
        body: dict[str, Any] = {
            "registration_secret": self.config.registration_secret, "name": self.config.name,
            "capabilities": self.config.capabilities, "executor_kind": self.executor.kind,
            "version": RUNNER_VERSION, "allowed_targets": self.config.allowed_targets,
        }
        async with self._client(auth=False) as c:
            if self.identity is not None:
                # Provisioned runner: prove possession of the pinned node key (single-use challenge).
                ch = await c.post("/api/v1/runners/enroll-challenge", json={
                    "registration_secret": self.config.registration_secret, "name": self.config.name})
                ch.raise_for_status()
                challenge = ch.json()
                body["nonce"] = challenge["nonce"]
                body["signature"] = attestation.sign_enrollment(self.identity, str(challenge["runner_id"]),
                                                                challenge["nonce"])
            r = await c.post("/api/v1/runners/register", json=body)
        r.raise_for_status()
        data = r.json()
        self.credential = data["credential"]
        self.runner_id = str(data["runner_id"])
        self.lease_seconds = int(data["lease_seconds"])
        return dict(data)

    async def heartbeat(self, running: list[str]) -> list[str]:
        async with self._client() as c:
            r = await c.post("/api/v1/runner/heartbeat", json={"running_job_ids": running})
        r.raise_for_status()
        return list(r.json().get("cancel_job_ids", []))

    async def claim(self) -> ClaimedJob | None:
        async with self._client() as c:
            r = await c.post("/api/v1/runner/jobs/claim", json={})
        if r.status_code == 204:
            return None
        r.raise_for_status()
        d = r.json()
        return ClaimedJob(job_id=d["job_id"], kind=d["kind"], params=d["params"], lease_token=d["lease_token"],
                          timeout_seconds=int(d["timeout_seconds"]), attempt=int(d["attempt"]), target_id=d.get("target_id"))

    async def _job_heartbeat(self, job: ClaimedJob) -> bool:
        async with self._client() as c:
            r = await c.post(f"/api/v1/runner/jobs/{job.job_id}/heartbeat", json={"lease_token": job.lease_token})
        if r.status_code == 409:
            raise LeaseLostError(job.job_id)
        r.raise_for_status()
        return bool(r.json().get("cancel_requested"))

    async def fetch_bundle(self, target_id: str, sha: str) -> bytes:
        async with self._client() as c:
            r = await c.get("/api/v1/runner/lab-repo/bundle", params={"sha": sha, "target_id": target_id})
        r.raise_for_status()
        if r.headers.get("X-Lab-Commit") != sha:
            raise RuntimeError("bundle commit mismatch")
        return r.content

    async def upload_artifact(self, job: ClaimedJob, kind: str, filename: str, data: bytes) -> dict[str, Any]:
        content_type = "application/json" if filename.endswith(".json") else "text/plain"
        async with self._client() as c:
            r = await c.post(f"/api/v1/runner/jobs/{job.job_id}/artifacts",
                             data={"lease_token": job.lease_token, "kind": kind},
                             files={"file": (filename, data, content_type)})
        r.raise_for_status()
        return dict(r.json())

    async def _report(self, path: str, body: dict[str, Any], attempts: int = 5) -> dict[str, Any] | None:
        delay = 0.5
        for _ in range(attempts):
            try:
                async with self._client() as c:
                    r = await c.post(path, json=body)
                if r.status_code == 409:
                    raise LeaseLostError(path)
                r.raise_for_status()
                return dict(r.json())
            except (httpx.TransportError, httpx.HTTPStatusError) as exc:
                if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code < 500:
                    raise
                await asyncio.sleep(delay)
                delay = min(delay * 2, 10)
        return None

    async def run_job(self, job: ClaimedJob) -> dict[str, Any] | None:
        workdir = self.config.workdir / job.job_id
        workdir.mkdir(parents=True, exist_ok=True)
        try:
            return await self._run_job_in(job, workdir)
        finally:
            # The per-job scratch directory (bundles, checkouts, fault files) never outlives the job.
            await asyncio.to_thread(shutil.rmtree, workdir, True)

    async def _host_claims(self) -> dict[str, Any]:
        claims = getattr(self.executor, "host_claims", None)
        if claims is None:
            return {"executor": self.executor.kind}
        try:
            return {"executor": self.executor.kind, **dict(await claims())}
        except Exception as exc:  # host facts are evidence; their absence is reported, not hidden
            return {"executor": self.executor.kind, "host_claims_error": type(exc).__name__}

    async def _attest(self, job: ClaimedJob, result: RunnerResult, uploaded: list[dict[str, str]]) -> dict[str, Any]:
        """Signed evidence manifest for a real result (ADR-0015)."""

        assert self.identity is not None
        if self.runner_id is None:
            raise RuntimeError("runner id unknown; cannot attest")
        manifest = attestation.build_manifest(
            runner_id=self.runner_id, runner_name=self.config.name, key_fingerprint=attestation.fingerprint(self.identity),
            job_id=job.job_id, job_kind=job.kind, attempt=job.attempt, target_id=job.target_id, payload=job.params,
            lease_token=job.lease_token, result_json=result.model_dump(mode="json"), artifacts=uploaded,
            host=await self._host_claims(), runner_version=RUNNER_VERSION)
        return attestation.sign_manifest(self.identity, manifest)

    async def _run_job_in(self, job: ClaimedJob, workdir: Path) -> dict[str, Any] | None:
        cancel = asyncio.Event()
        uploaded: list[dict[str, str]] = []

        async def upload(kind: str, name: str, data: bytes) -> dict[str, Any]:
            reply = await self.upload_artifact(job, kind, name, data)
            uploaded.append({"kind": kind, "name": name, "sha256": attestation.sha256_hex(data)})
            return reply

        ctx = ExecutionContext(
            cancel=cancel, fetch_bundle=self.fetch_bundle,
            upload_artifact=upload,
            workdir=workdir, catalogue_root=self.config.catalogue_root, runner_version=RUNNER_VERSION,
            extras=self.config.extras,
        )
        lost = False

        async def keep_alive() -> None:
            nonlocal lost
            while True:
                await asyncio.sleep(max(1.0, self.lease_seconds / 3))
                try:
                    if await self._job_heartbeat(job):
                        cancel.set()
                except LeaseLostError:
                    lost = True
                    cancel.set()
                    return
                except httpx.TransportError:
                    continue

        beat = asyncio.create_task(keep_alive())
        try:
            result: RunnerResult = await asyncio.wait_for(self.executor.execute(job, ctx), timeout=job.timeout_seconds)
        except TimeoutError:
            result = RunnerResult(execution_mode="real" if self.executor.kind == "docker" else "simulated",
                                  status="failed", error={"code": "timeout", "timeout_seconds": job.timeout_seconds})
        except Exception as exc:  # executor bug or infrastructure error
            logger.exception("job %s failed in executor", job.job_id)
            result = RunnerResult(execution_mode="real" if self.executor.kind == "docker" else "simulated",
                                  status="failed", error={"code": type(exc).__name__, "detail": str(exc)[:300]})
        finally:
            beat.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await beat
        if lost:
            logger.warning("lease lost for %s; result discarded", job.job_id)
            return None
        try:
            if cancel.is_set() and result.error and result.error.get("code") == "cancelled":
                return await self._report(f"/api/v1/runner/jobs/{job.job_id}/cancelled", {"lease_token": job.lease_token})
            body: dict[str, Any] = {"lease_token": job.lease_token, "result": result.model_dump(mode="json")}
            if result.execution_mode == "real":
                body["attestation"] = await self._attest(job, result, uploaded)
            return await self._report(f"/api/v1/runner/jobs/{job.job_id}/complete", body)
        except LeaseLostError:
            return None

    async def run_once(self) -> dict[str, Any] | None:
        if self.credential is None:
            await self.register()
        await self.heartbeat([])
        job = await self.claim()
        if job is None:
            return None
        return await self.run_job(job)

    async def run_forever(self) -> None:  # pragma: no cover - process loop
        while True:
            try:
                await self.run_once()
                self._backoff = 1.0
                await asyncio.sleep(self.config.poll_seconds)
            except (httpx.TransportError, httpx.HTTPStatusError) as exc:
                if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code in (401, 403):
                    self.credential = None  # re-register (e.g. credential rotated or expired)
                logger.warning("runner disconnected (%s); retrying in %.1fs", type(exc).__name__, self._backoff)
                await asyncio.sleep(self._backoff + random.uniform(0, 0.5))  # noqa: S311
                self._backoff = min(self._backoff * 2, self.config.max_backoff_seconds)


def main() -> None:  # pragma: no cover - process entry
    parser = argparse.ArgumentParser(prog="ghosttrace-runner")
    parser.add_argument("--api", default=os.environ.get("GHOSTTRACE_API", "http://127.0.0.1:8080"))
    parser.add_argument("--name", default=os.environ.get("GHOSTTRACE_RUNNER_NAME", "lab-runner-1"))
    parser.add_argument("--executor", choices=["docker", "simulated"], default=os.environ.get("GHOSTTRACE_RUNNER_EXECUTOR", "docker"))
    parser.add_argument("--catalogue", default=os.environ.get("GHOSTTRACE_FAULT_CATALOGUE", "examples/customer-support-agent"))
    parser.add_argument("--lab-mirror", default=os.environ.get("GHOSTTRACE_LAB_MIRROR", "/var/lib/ghosttrace-runner/lab-mirror"))
    # Lab stack operations: the stable source symlink that compose.lab.yaml builds from, and the compose file.
    parser.add_argument("--lab-src-dir", default=os.environ.get("GHOSTTRACE_LAB_SRC", "/var/lib/ghosttrace-runner/lab-src"))
    parser.add_argument("--lab-compose-file",
                        default=os.environ.get("GHOSTTRACE_LAB_COMPOSE_FILE", "deploy/lab-host/compose.lab.yaml"))
    # ADR-0014: the lab network the acceptance probes join, and the lab's service token they use.
    parser.add_argument("--lab-network", default=os.environ.get("GHOSTTRACE_LAB_NETWORK", "ghosttrace-lab_lab-internal"))
    # Per-job scratch (bundles, checkouts mounted into sandboxes). Must be visible to the Docker
    # daemon: under systemd PrivateTmp=yes the runner's /tmp is not the daemon's /tmp.
    parser.add_argument("--workdir", default=os.environ.get("GHOSTTRACE_RUNNER_WORKDIR",
                                                            "/var/lib/ghosttrace-runner/work"))
    # ADR-0015: node identity. The public half is printed with --print-public-key for the admin to pin.
    parser.add_argument("--identity-key", default=os.environ.get("GHOSTTRACE_RUNNER_IDENTITY_KEY",
                                                                 "/var/lib/ghosttrace-runner/node-identity.pem"))
    parser.add_argument("--print-public-key", action="store_true",
                        help="create the node key if missing, print its public key and fingerprint, and exit")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    if args.print_public_key:
        key = attestation.load_or_create_identity(Path(args.identity_key))
        print(json.dumps({"public_key": attestation.public_key_text(key),  # noqa: T201 - CLI output
                          "fingerprint": attestation.fingerprint(key)}))
        return
    if args.executor == "docker":
        from ghosttrace.runner.executors.docker import DockerLabExecutor

        executor: JobExecutor = DockerLabExecutor(lab_mirror=Path(args.lab_mirror))
        caps = ["docker", "repro.run", "verify.run", "lab.inject_fault", "lab.restore_fault", "lab.apply_patch",
                "lab.health_check"]
    else:
        from ghosttrace.runner.executors.fake import FakeLabExecutor

        executor = FakeLabExecutor()
        caps = ["simulated", "repro.run", "verify.run", "lab.inject_fault", "lab.restore_fault", "lab.apply_patch",
                "lab.health_check"]
    config = RunnerConfig(api_base=args.api, name=args.name, capabilities=caps,
                          registration_secret=os.environ.get("RUNNER_REGISTRATION_SECRET"),
                          credential=os.environ.get("GHOSTTRACE_RUNNER_CREDENTIAL"),
                          catalogue_root=Path(args.catalogue), workdir=Path(args.workdir),
                          identity_key=Path(args.identity_key) if args.executor == "docker" else None,
                          extras={"lab_src_dir": args.lab_src_dir, "lab_compose_file": args.lab_compose_file,
                                  "lab_network": args.lab_network,
                                  # same value as SUPPORT_SERVICE_TOKEN in deploy/lab-host/.env
                                  "lab_service_token": os.environ.get("GHOSTTRACE_LAB_SERVICE_TOKEN", "")})
    asyncio.run(RunnerAgent(config, executor).run_forever())
