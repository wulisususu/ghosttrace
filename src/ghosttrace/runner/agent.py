# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Remote lab runner agent (``ghosttrace-runner``).

Pull model: register (registration secret → scoped credential) → loop
{heartbeat, claim, execute with per-job lease heartbeats, report}. Network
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


class LeaseLostError(RuntimeError):
    pass


class RunnerAgent:
    def __init__(self, config: RunnerConfig, executor: JobExecutor, *,
                 transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.config = config
        self.executor = executor
        self.transport = transport
        self.credential = config.credential
        self.lease_seconds = 60
        self._backoff = 1.0

    def _client(self, auth: bool = True) -> httpx.AsyncClient:
        headers = {"Authorization": f"Bearer {self.credential}"} if auth and self.credential else {}
        return httpx.AsyncClient(base_url=self.config.api_base, headers=headers, timeout=30, transport=self.transport)

    async def register(self) -> dict[str, Any]:
        if not self.config.registration_secret:
            raise RuntimeError("no credential and no registration secret configured")
        async with self._client(auth=False) as c:
            r = await c.post("/api/v1/runners/register", json={
                "registration_secret": self.config.registration_secret, "name": self.config.name,
                "capabilities": self.config.capabilities, "executor_kind": self.executor.kind,
                "version": RUNNER_VERSION, "allowed_targets": self.config.allowed_targets,
            })
        r.raise_for_status()
        data = r.json()
        self.credential = data["credential"]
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

    async def _run_job_in(self, job: ClaimedJob, workdir: Path) -> dict[str, Any] | None:
        cancel = asyncio.Event()
        ctx = ExecutionContext(
            cancel=cancel, fetch_bundle=self.fetch_bundle,
            upload_artifact=lambda kind, name, data: self.upload_artifact(job, kind, name, data),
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
            return await self._report(f"/api/v1/runner/jobs/{job.job_id}/complete",
                                      {"lease_token": job.lease_token, "result": result.model_dump(mode="json")})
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
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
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
                          catalogue_root=Path(args.catalogue),
                          extras={"lab_src_dir": args.lab_src_dir, "lab_compose_file": args.lab_compose_file})
    asyncio.run(RunnerAgent(config, executor).run_forever())


_ = json
