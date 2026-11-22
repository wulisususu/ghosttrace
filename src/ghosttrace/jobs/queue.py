# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""PostgreSQL lease job queue (PRD §9.4, O7).

claim → (heartbeat)* → complete | fail, with lease expiry, bounded retries,
idempotent terminal transitions and cooperative cancellation. On PostgreSQL the
claim uses ``FOR UPDATE SKIP LOCKED``; on SQLite a compare-and-set update gives
the same at-most-one-owner guarantee for tests and local runs.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import uuid
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import and_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ghosttrace.audit import chain
from ghosttrace.db.models import Job

TERMINAL = {"succeeded", "failed", "cancelled", "dead"}


class LeaseLost(RuntimeError):
    """The caller no longer owns the job's lease (expired or reassigned)."""


class IdempotencyConflict(ValueError):
    """The idempotency key already names a different job (kind or payload). The API answers 409."""


def payload_digest(payload: dict[str, Any]) -> str:
    return "sha256:" + hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()


async def enqueue(
    session: AsyncSession, *, kind: str, executor: str, payload: dict[str, Any], owner_id: str, project_id: str,
    target_id: uuid.UUID | None = None, idempotency_key: str | None = None,
    required_capabilities: Sequence[str] = (), timeout_seconds: int = 600, max_attempts: int = 3,
    priority: int = 100,
) -> tuple[Job, bool]:
    """Returns (job, created). An existing idempotency key returns the original job."""

    if idempotency_key:
        existing = (await session.execute(select(Job).where(Job.idempotency_key == idempotency_key))).scalar_one_or_none()
        if existing is not None:
            if existing.payload_digest != payload_digest(payload) or existing.kind != kind:
                raise IdempotencyConflict("idempotency key reused for a different job")
            return existing, False
    job = Job(kind=kind, executor=executor, payload=payload, payload_digest=payload_digest(payload),
              owner_id=owner_id, project_id=project_id, target_id=target_id, idempotency_key=idempotency_key,
              required_capabilities=list(required_capabilities), timeout_seconds=timeout_seconds,
              max_attempts=max_attempts, priority=priority, status="queued")
    session.add(job)
    await session.flush()
    await chain.append(session, actor_id=owner_id, action="job.enqueue", entity_type="job", entity_id=job.id,
                       details={"kind": kind, "executor": executor, "payload_digest": job.payload_digest})
    return job, True


async def claim(
    session: AsyncSession, *, executor: str, owner: str, lease_seconds: int,
    kinds: Iterable[str] | None = None, capabilities: Iterable[str] | None = None,
    target_ids: Iterable[str] | None = None, runner_id: uuid.UUID | None = None, now: datetime | None = None,
) -> Job | None:
    now = now or datetime.now(UTC)
    await _expire_leases(session, executor=executor, now=now)
    query = select(Job).where(Job.executor == executor, Job.status == "queued", Job.cancel_requested.is_(False))
    if kinds is not None:
        query = query.where(Job.kind.in_(list(kinds)))
    query = query.order_by(Job.priority.asc(), Job.created_at.asc()).limit(20)
    if session.get_bind().dialect.name == "postgresql":
        query = query.with_for_update(skip_locked=True)
    caps = set(capabilities or [])
    allowed_targets = {str(t) for t in target_ids} if target_ids is not None else None
    for job in (await session.execute(query)).scalars().all():
        if caps and not set(job.required_capabilities or []) <= caps:
            continue
        if allowed_targets is not None and allowed_targets and str(job.target_id) not in allowed_targets:
            continue
        token = secrets.token_hex(16)
        result = await session.execute(
            update(Job).where(Job.id == job.id, Job.status == "queued")
            .values(status="running", lease_owner=owner, lease_token=token,
                    lease_expires_at=now + timedelta(seconds=lease_seconds), heartbeat_at=now,
                    attempts=Job.attempts + 1, started_at=job.started_at or now, runner_id=runner_id,
                    updated_at=now)
            .execution_options(synchronize_session=False)
        )
        if result.rowcount == 1:  # type: ignore[attr-defined]
            await session.flush()
            await session.refresh(job)
            return job
    return None


async def expire_leases(session: AsyncSession, *, executor: str, now: datetime | None = None) -> None:
    """Requeue (or dead-letter) jobs whose lease expired; public for callers that count running jobs."""

    await _expire_leases(session, executor=executor, now=now or datetime.now(UTC))


async def _expire_leases(session: AsyncSession, *, executor: str, now: datetime) -> None:
    expired = (await session.execute(
        select(Job).where(Job.executor == executor, Job.status.in_(("running", "leased")),
                          Job.lease_expires_at < now)
    )).scalars().all()
    for job in expired:
        if job.cancel_requested:
            job.status, job.finished_at = "cancelled", now
            job.error = {"code": "cancelled", "message": "cancelled; lease expired before acknowledgement"}
        elif job.attempts >= job.max_attempts:
            job.status, job.finished_at = "dead", now
            job.error = {"code": "lease_expired", "message": f"lease expired after {job.attempts} attempt(s)"}
        else:
            job.status = "queued"
        job.lease_owner = job.lease_token = None
        job.lease_expires_at = None
    if expired:
        await session.flush()


async def _owned(session: AsyncSession, job_id: uuid.UUID, token: str) -> Job:
    # Reload: the caller's session may hold the row from before another worker took the lease.
    job = await session.get(Job, job_id, with_for_update=session.get_bind().dialect.name == "postgresql",
                            populate_existing=True)
    if job is None:
        raise KeyError(str(job_id))
    if job.lease_token != token or job.status not in ("running", "leased"):
        raise LeaseLost(f"lease for job {job_id} is not held by caller")
    return job


async def heartbeat(session: AsyncSession, job_id: uuid.UUID, token: str, *, lease_seconds: int) -> bool:
    """Extend the lease; returns True when cancellation was requested."""

    job = await _owned(session, job_id, token)
    now = datetime.now(UTC)
    job.heartbeat_at = now
    job.lease_expires_at = now + timedelta(seconds=lease_seconds)
    await session.flush()
    return bool(job.cancel_requested)


async def complete(session: AsyncSession, job_id: uuid.UUID, token: str, result: dict[str, Any]) -> Job:
    job = await session.get(Job, job_id)
    if job is not None and job.status == "succeeded" and job.result == result:
        return job  # idempotent replay of the same completion
    job = await _owned(session, job_id, token)
    now = datetime.now(UTC)
    job.status, job.result, job.finished_at = "succeeded", result, now
    job.lease_token = job.lease_owner = None
    job.lease_expires_at = None
    await session.flush()
    await chain.append(session, actor_id=f"job-executor:{job.executor}", action="job.succeeded", entity_type="job",
                       entity_id=job.id, decision="succeeded", details={"kind": job.kind})
    return job


async def fail(session: AsyncSession, job_id: uuid.UUID, token: str, error: dict[str, Any], *, retryable: bool) -> Job:
    job = await _owned(session, job_id, token)
    now = datetime.now(UTC)
    if job.cancel_requested:
        job.status = "cancelled"
    elif retryable and job.attempts < job.max_attempts:
        job.status = "queued"
    else:
        job.status = "failed"
    job.error = error
    job.lease_token = job.lease_owner = None
    job.lease_expires_at = None
    if job.status in TERMINAL:
        job.finished_at = now
    await session.flush()
    await chain.append(session, actor_id=f"job-executor:{job.executor}", action=f"job.{job.status}",
                       entity_type="job", entity_id=job.id, decision=job.status,
                       details={"kind": job.kind, "error": {k: str(v)[:300] for k, v in error.items()}})
    return job


async def acknowledge_cancel(session: AsyncSession, job_id: uuid.UUID, token: str) -> Job:
    job = await _owned(session, job_id, token)
    job.status, job.finished_at = "cancelled", datetime.now(UTC)
    job.error = {"code": "cancelled", "message": "cancelled by request; executor stopped"}
    job.lease_token = job.lease_owner = None
    job.lease_expires_at = None
    await session.flush()
    return job


async def cancel(session: AsyncSession, job_id: uuid.UUID, *, actor_id: str) -> Job:
    # Lock and reload: a job claimed since the caller last read it must get a cancel request, not be
    # marked "cancelled before start" while a worker runs it.
    job = await session.get(Job, job_id, with_for_update=session.get_bind().dialect.name == "postgresql",
                            populate_existing=True)
    if job is None:
        raise KeyError(str(job_id))
    if job.status in TERMINAL:
        return job
    if job.status == "queued":
        job.status, job.finished_at = "cancelled", datetime.now(UTC)
        job.error = {"code": "cancelled", "message": f"cancelled by {actor_id} before start"}
    else:
        job.cancel_requested = True
    await session.flush()
    await chain.append(session, actor_id=actor_id, action="job.cancel", entity_type="job", entity_id=job.id,
                       details={"status": job.status})
    return job


def is_terminal(job: Job) -> bool:
    return job.status in TERMINAL


_ = (and_, or_)
