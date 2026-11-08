# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Request-size enforcement on bytes actually received, and runner scratch-space cleanup."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest

from ghosttrace.api.app import create_app
from ghosttrace.config import set_settings
from ghosttrace.runner.agent import RunnerAgent, RunnerConfig
from ghosttrace.runner.executors.base import ClaimedJob, ExecutionContext
from ghosttrace.runner.protocol import RunnerResult
from tests.conftest import AUTH

pytestmark = [pytest.mark.pg, pytest.mark.integration, pytest.mark.security]


async def _chunks(total: int, size: int = 4096) -> AsyncIterator[bytes]:
    sent = 0
    while sent < total:
        n = min(size, total - sent)
        sent += n
        yield b"x" * n


async def test_chunked_body_without_content_length_is_cut_off(api, settings) -> None:  # type: ignore[no-untyped-def]
    set_settings(settings.model_copy(update={"ghosttrace_max_body_bytes": 32_768}))
    request = api.build_request("POST", "/api/v1/session", content=_chunks(200_000),
                                headers={"Content-Type": "application/json"})
    assert "content-length" not in request.headers  # streamed: the old header-only check saw nothing
    response = await api.send(request)
    assert response.status_code == 413
    body = response.json()
    assert body["error"]["code"] == "payload_too_large" and body["error"]["details"]["limit_bytes"] == 32_768
    assert body["request_id"] == response.headers["X-Request-Id"]


async def test_understated_content_length_is_still_enforced(api, settings) -> None:  # type: ignore[no-untyped-def]
    set_settings(settings.model_copy(update={"ghosttrace_max_body_bytes": 32_768}))
    payload = b'{"token":"' + b"a" * 100_000 + b'"}'
    response = await api.post("/api/v1/session", content=payload,
                              headers={"Content-Type": "application/json", "Content-Length": "20"})
    # The client claims 20 bytes but sends ~100 KB; the server counts what actually arrives.
    assert response.status_code == 413 and response.json()["error"]["code"] == "payload_too_large"


async def test_small_streamed_body_still_works(api, settings) -> None:  # type: ignore[no-untyped-def]
    async def body() -> AsyncIterator[bytes]:
        yield b'{"token": "test-viewer-token-'
        yield b'0123456789"}'

    response = await api.post("/api/v1/session", content=body(), headers={"Content-Type": "application/json"})
    assert response.status_code == 200 and response.json()["actor_id"] == "viewer"
    assert (await api.get("/api/v1/session/me", headers=AUTH["viewer"])).status_code == 200


class _WorkdirRecorder:
    kind = "simulated"

    def __init__(self) -> None:
        self.seen: Path | None = None

    async def execute(self, job: ClaimedJob, ctx: ExecutionContext) -> RunnerResult:
        self.seen = ctx.workdir
        (ctx.workdir / "src-checkout").mkdir()
        (ctx.workdir / "src-checkout" / "file.py").write_text("x = 1\n")
        (ctx.workdir / "abc.bundle").write_bytes(b"bundle")
        return RunnerResult(execution_mode="simulated", status="failed", error={"code": "boom"})


async def test_runner_removes_the_job_workdir_after_every_job(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                              api) -> None:  # type: ignore[no-untyped-def]
    recorder = _WorkdirRecorder()
    agent = RunnerAgent(RunnerConfig(api_base="http://gt.test", name="cleanup", capabilities=["simulated"],
                                     registration_secret="x" * 32, workdir=tmp_path / "runner"),
                        recorder, transport=httpx.ASGITransport(app=create_app()))

    async def fake_report(path: str, body: dict) -> dict:  # type: ignore[type-arg]
        return {"reported": path}

    monkeypatch.setattr(agent, "_report", fake_report)
    job = ClaimedJob(job_id="job-cleanup-0001", kind="repro.run", params={}, lease_token="l", timeout_seconds=30,
                     attempt=1)
    out = await agent.run_job(job)
    assert out == {"reported": "/api/v1/runner/jobs/job-cleanup-0001/complete"}
    assert recorder.seen == tmp_path / "runner" / "job-cleanup-0001"
    assert not recorder.seen.exists(), "per-job scratch space must not outlive the job"
