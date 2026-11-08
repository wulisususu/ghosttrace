# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Executor interface used by the runner agent."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from ghosttrace.runner.protocol import RunnerResult


@dataclass
class ClaimedJob:
    job_id: str
    kind: str
    params: dict[str, Any]
    lease_token: str
    timeout_seconds: int
    attempt: int
    target_id: str | None = None


@dataclass
class ExecutionContext:
    cancel: asyncio.Event
    fetch_bundle: Callable[[str, str], Awaitable[bytes]]  # (target_id, sha) -> git bundle bytes
    upload_artifact: Callable[[str, str, bytes], Awaitable[dict[str, Any]]]  # (kind, filename, data)
    workdir: Path
    catalogue_root: Path  # trusted copy of the fault catalogue (failure/verification tests)
    runner_version: str = "ghosttrace-runner/0.1.0"
    extras: dict[str, Any] = field(default_factory=dict)


class JobExecutor(Protocol):
    kind: str  # "docker" | "simulated"

    async def execute(self, job: ClaimedJob, ctx: ExecutionContext) -> RunnerResult: ...
