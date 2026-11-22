# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Simulated executor (FakeRunner). Every result is ``execution_mode="simulated"``.

It exercises the whole protocol (claim, heartbeat, artifacts, completion,
cancellation) with deterministic outcomes derived from the job parameters.
It never runs code and can never yield a verified fact.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from ghosttrace.runner.executors.base import ClaimedJob, ExecutionContext
from ghosttrace.runner.protocol import (
    ACCEPTANCE_STAGES,
    EnvironmentReport,
    LabAcceptanceReport,
    RunnerResult,
    RunOutcome,
    StageReport,
    TestRunReport,
)


def replay_route(request: dict[str, Any]) -> str:
    return f"mcp:{request['tool']}" if request.get("kind") == "mcp_tool" else str(request["path"])


class FakeLabExecutor:
    kind = "simulated"

    def __init__(self, *, behaviour: dict[str, Any] | None = None, delay_seconds: float = 0.0) -> None:
        # behaviour overrides, e.g. {"repro.run": "not_reproduced", "verify.run": "after_fails"}
        self.behaviour = behaviour or {}
        self.delay_seconds = delay_seconds

    def _env(self, sha: str, ctx: ExecutionContext, lock_digest: str | None = None,
             baseline_image: str | None = None) -> EnvironmentReport:
        return EnvironmentReport(source_commit=sha, image_digest="simulated", baseline_image_digest=baseline_image,
                                 lock_digest=lock_digest,
                                 resource_limits={"cpus": "1", "memory": "768m", "pids": "256"},
                                 network="internal", runner_version=ctx.runner_version)

    async def execute(self, job: ClaimedJob, ctx: ExecutionContext) -> RunnerResult:
        for _ in range(int(self.delay_seconds * 10)):
            if ctx.cancel.is_set():
                return RunnerResult(execution_mode="simulated", status="failed", error={"code": "cancelled"})
            await asyncio.sleep(0.1)
        p = job.params
        mode = self.behaviour.get(job.kind, "default")
        if job.kind == "repro.run":
            sig = p["manifest"]["expected_failure"]
            n = int(p["manifest"]["runs"])
            fail = mode != "not_reproduced"
            route = replay_route(p["manifest"]["input"])
            runs = [RunOutcome(run_index=i, route=route, http_status=sig.get("http_status") if fail else 200,
                               exception_type=sig.get("exception_type") if fail else None,
                               top_frame_function=sig.get("top_frame_function") if fail else None,
                               top_frame_file=sig.get("top_frame_file") if fail else None,
                               duration_ms=12, log_excerpt="simulated replay") for i in range(n)]
            await ctx.upload_artifact("replay_log", "replay.json", json.dumps([r.model_dump() for r in runs]).encode())
            return RunnerResult(execution_mode="simulated", status="succeeded",
                                environment=self._env(p["manifest"]["source_commit"], ctx,
                                                      p["manifest"].get("lock_digest")), runs=runs)
        if job.kind == "verify.run":
            sig = p["manifest"]["expected_failure"]
            n = int(p["manifest"]["runs"])
            route = replay_route(p["manifest"]["input"])
            before = [RunOutcome(run_index=i, route=route, http_status=sig.get("http_status"),
                                 exception_type=sig.get("exception_type"), top_frame_function=sig.get("top_frame_function"),
                                 top_frame_file=sig.get("top_frame_file"), duration_ms=10) for i in range(n)]
            after_fail = mode == "after_fails"
            after = [RunOutcome(run_index=100 + i, route=route, http_status=sig.get("http_status") if after_fail else 200,
                                exception_type=sig.get("exception_type") if after_fail else None,
                                top_frame_function=sig.get("top_frame_function") if after_fail else None,
                                top_frame_file=sig.get("top_frame_file") if after_fail else None, duration_ms=9)
                     for i in range(n)]
            tests = p["tests"]
            return RunnerResult(
                execution_mode="simulated", status="succeeded",
                environment=self._env(p["baseline_sha"], ctx, p["manifest"].get("lock_digest"), "simulated"),
                runs=before + after,
                before=TestRunReport(selection=[tests["failure_test"]], exit_code=0, passed=1, failed=0, errors=0,
                                     skipped=0, duration_ms=50),
                after=TestRunReport(selection=[tests["verification_test"]], exit_code=1 if after_fail else 0,
                                    passed=0 if after_fail else 2, failed=1 if after_fail else 0, errors=0, skipped=0,
                                    duration_ms=60),
                regression=TestRunReport(selection=list(tests["regression_suite"]),
                                         exit_code=1 if mode == "regression_fails" else 0, passed=5,
                                         failed=1 if mode == "regression_fails" else 0, errors=0, skipped=0,
                                         duration_ms=120),
            )
        if job.kind == "lab.apply_patch":
            # The three acceptance stages are walked so the protocol is exercised; nothing was deployed,
            # and the control plane never turns a simulated apply into business_recovered.
            stages: list[StageReport] = []
            for s in ACCEPTANCE_STAGES:
                stages.append(StageReport(stage=s, ok=mode != f"{s}_fails", detail={"simulated": True}))
                if not stages[-1].ok:
                    break
            report = LabAcceptanceReport(service=p["service"], commit=p["applied_commit"], stages=stages)
            failed = report.failed_stage()
            return RunnerResult(execution_mode="simulated", status="failed" if failed else "succeeded",
                                acceptance=report, lab={"action": job.kind, "simulated": True,
                                                        "commit": p["applied_commit"]},
                                error={"code": f"{failed}_failed", "stage": failed} if failed else None)
        if job.kind in ("lab.inject_fault", "lab.restore_fault", "lab.health_check"):
            return RunnerResult(execution_mode="simulated", status="succeeded",
                                lab={"action": job.kind, "simulated": True, "restore_verified": job.kind == "lab.restore_fault",
                                     "healthy": True, "commit": p.get("lab_commit")})
        return RunnerResult(execution_mode="simulated", status="failed", error={"code": "unsupported_kind"})
