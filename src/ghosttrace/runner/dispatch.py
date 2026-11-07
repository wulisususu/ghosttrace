# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""LabRunner port implementation: typed runner jobs on the lease queue.

``submit`` validates the parameters against the protocol models and enqueues a
``runner`` job with the capability it needs; runners pull it over HTTP. When a
runner reports a result, ``record_result`` validates it and hands it to the
domain hook registered for the job kind (reproduction, verification, lab
experiment, lab apply). Simulated results are passed through unchanged with
``execution_mode="simulated"`` so domains can refuse to treat them as real.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable, Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ghosttrace.config import get_settings
from ghosttrace.db.models import Job, Runner
from ghosttrace.domain.ports import RunnerJobSpec
from ghosttrace.jobs import queue
from ghosttrace.runner.protocol import REQUIRED_CAPABILITY, RunnerResult, validate_params

ResultHook = Callable[[AsyncSession, Job, RunnerResult | None, dict[str, Any] | None], Awaitable[None]]
RESULT_HOOKS: dict[str, ResultHook] = {}


def on_result(kind: str) -> Callable[[ResultHook], ResultHook]:
    def register(fn: ResultHook) -> ResultHook:
        RESULT_HOOKS[kind] = fn
        return fn

    return register


class RunnerDispatcher:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def submit(self, spec: RunnerJobSpec, *, owner_id: str, project_id: str,
                     idempotency_key: str | None = None) -> uuid.UUID:
        params = validate_params(spec.kind, dict(spec.params))
        caps = tuple(dict.fromkeys((REQUIRED_CAPABILITY[spec.kind], *spec.required_capabilities)))
        job, _ = await queue.enqueue(
            self.session, kind=spec.kind, executor="runner", payload=params, owner_id=owner_id,
            project_id=project_id, target_id=uuid.UUID(spec.target_id), idempotency_key=idempotency_key,
            required_capabilities=caps, timeout_seconds=spec.timeout_seconds, max_attempts=2,
        )
        return job.id

    async def status(self, job_id: uuid.UUID) -> Mapping[str, Any]:
        job = await self.session.get(Job, job_id)
        if job is None:
            raise KeyError(str(job_id))
        return {"status": job.status, "result": job.result, "error": job.error, "attempts": job.attempts}

    async def cancel(self, job_id: uuid.UUID, *, actor_id: str) -> None:
        await queue.cancel(self.session, job_id, actor_id=actor_id)


async def record_result(session: AsyncSession, job: Job, token: str, result: RunnerResult) -> Job:
    """Runner reported a result: complete/fail the lease and run the domain hook."""

    payload = result.model_dump(mode="json")
    if result.status == "succeeded":
        job = await queue.complete(session, job.id, token, payload)
    else:
        job = await queue.fail(session, job.id, token, {"code": "runner_failed", "result": payload,
                                                        **(result.error or {})}, retryable=False)
    hook = RESULT_HOOKS.get(job.kind)
    if hook is not None:
        await hook(session, job, result, None)
    return job


async def record_failure(session: AsyncSession, job: Job, token: str, error: dict[str, Any], *, retryable: bool) -> Job:
    job = await queue.fail(session, job.id, token, error, retryable=retryable)
    if job.status in ("failed", "dead", "cancelled"):
        hook = RESULT_HOOKS.get(job.kind)
        if hook is not None:
            await hook(session, job, None, error)
    return job


async def mark_offline_runners(session: AsyncSession) -> int:
    cutoff = datetime.now(UTC) - timedelta(seconds=get_settings().runner_offline_after_seconds)
    rows = (await session.execute(select(Runner).where(Runner.status == "online",
                                                       Runner.last_heartbeat_at < cutoff))).scalars().all()
    for runner in rows:
        runner.status = "offline"
    if rows:
        await session.flush()
    return len(rows)


async def sweep_dead_runner_jobs(session: AsyncSession) -> int:
    """Lease expiry handling for runner jobs (reclaimed or dead-lettered by the queue)."""

    await queue._expire_leases(session, executor="runner", now=datetime.now(UTC))
    dead = (await session.execute(select(Job).where(Job.executor == "runner", Job.status == "dead",
                                                    Job.result.is_(None)))).scalars().all()
    for job in dead:
        hook = RESULT_HOOKS.get(job.kind)
        if hook is not None:
            await hook(session, job, None, job.error or {"code": "lease_expired"})
        job.result = {"dead_letter_handled": True}
    if dead:
        await session.flush()
    return len(dead)
