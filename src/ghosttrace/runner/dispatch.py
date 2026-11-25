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
    await deliver(session, job, result, None)
    return job


async def record_failure(session: AsyncSession, job: Job, token: str, error: dict[str, Any], *, retryable: bool) -> Job:
    job = await queue.fail(session, job.id, token, error, retryable=retryable)
    if job.status in ("failed", "dead", "cancelled"):
        await deliver(session, job, None, error)
    return job


async def deliver(session: AsyncSession, job: Job, result: RunnerResult | None, error: dict[str, Any] | None) -> None:
    """Hand a finished runner job to its domain hook and record that it was delivered.

    Jobs that end without a result of their own (failed, dead, cancelled) get
    ``{"result_hook": "delivered"}`` so the dead-letter sweep never delivers them twice.
    """

    hook = RESULT_HOOKS.get(job.kind)
    if hook is not None:
        await hook(session, job, result, error)
    if job.result is None:
        job.result = {"result_hook": "delivered", "status": job.status}
    await session.flush()


async def mark_offline_runners(session: AsyncSession) -> int:
    cutoff = datetime.now(UTC) - timedelta(seconds=get_settings().runner_offline_after_seconds)
    rows = (await session.execute(select(Runner).where(Runner.status == "online",
                                                       Runner.last_heartbeat_at < cutoff))).scalars().all()
    for runner in rows:
        runner.status = "offline"
    if rows:
        await session.flush()
    return len(rows)


async def sweep_dead_runner_jobs(session: AsyncSession, *, batch: int = 50) -> int:
    """Hand runner jobs that ended without any runner report to their result hook (spec job-recovery-hardening).

    A runner that dies leaves its job ``running`` with an expired lease; the queue dead-letters it
    (or cancels it when a cancel was requested). An operator can also cancel a queued runner job.
    Nothing reports on those jobs, so without this sweep a reproduction or verification stays
    ``running``, an apply stays ``dispatched`` (its git rollback never scheduled) and an inject
    stays ``preparing``. Hooks receive ``result=None`` and the job error; each job is delivered once.
    """

    await queue.expire_leases(session, executor="runner")
    query = (select(Job).where(Job.executor == "runner", Job.status.in_(("dead", "cancelled")), Job.result.is_(None))
             .order_by(Job.updated_at.asc()).limit(batch))
    if session.get_bind().dialect.name == "postgresql":
        query = query.with_for_update(skip_locked=True)
    dead = (await session.execute(query)).scalars().all()
    for job in dead:
        await deliver(session, job, None, job.error or {"code": "lease_expired"})
    return len(dead)
