# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Lease queue semantics on real PostgreSQL (SKIP LOCKED, leases, retries, cancel)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from ghosttrace.db.models import Job
from ghosttrace.jobs import queue

pytestmark = [pytest.mark.pg, pytest.mark.integration]


async def make_jobs(session, n: int) -> list[Job]:  # type: ignore[no-untyped-def]
    jobs = []
    for i in range(n):
        job, _ = await queue.enqueue(session, kind="test.kind", executor="worker", payload={"i": i},
                                     owner_id="admin", project_id="prj_demo", max_attempts=2)
        jobs.append(job)
    await session.commit()
    return jobs


async def test_concurrent_claims_never_share_a_job(engine, session) -> None:
    await make_jobs(session, 6)
    maker = async_sessionmaker(engine, expire_on_commit=False)

    async def worker(name: str) -> list[str]:
        got = []
        while True:
            async with maker() as s:
                job = await queue.claim(s, executor="worker", owner=name, lease_seconds=30)
                await s.commit()
            if job is None:
                return got
            got.append(str(job.id))

    results = await asyncio.gather(*(worker(f"w{i}") for i in range(4)))
    claimed = [j for r in results for j in r]
    assert len(claimed) == 6 and len(set(claimed)) == 6


async def test_expired_lease_is_reclaimed_then_dead_after_max_attempts(session) -> None:
    (job,) = await make_jobs(session, 1)
    first = await queue.claim(session, executor="worker", owner="a", lease_seconds=5)
    assert first and first.attempts == 1
    first_token = first.lease_token  # the ORM object is refreshed by later claims
    later = datetime.now(UTC) + timedelta(seconds=10)
    second = await queue.claim(session, executor="worker", owner="b", lease_seconds=5, now=later)
    assert second and second.id == job.id and second.attempts == 2 and second.lease_owner == "b"
    with pytest.raises(queue.LeaseLost):
        await queue.complete(session, job.id, first_token or "stale", {"x": 1})
    none = await queue.claim(session, executor="worker", owner="c", lease_seconds=5, now=later + timedelta(seconds=10))
    assert none is None
    await session.refresh(job)
    assert job.status == "dead" and job.error["code"] == "lease_expired"


async def test_completion_is_idempotent_and_retry_policy(session) -> None:
    a, b = await make_jobs(session, 2)
    ja = await queue.claim(session, executor="worker", owner="w", lease_seconds=30)
    token = ja.lease_token
    await queue.complete(session, ja.id, token, {"ok": True})
    again = await queue.complete(session, ja.id, token, {"ok": True})
    assert again.status == "succeeded"
    jb = await queue.claim(session, executor="worker", owner="w", lease_seconds=30)
    failed = await queue.fail(session, jb.id, jb.lease_token, {"code": "boom"}, retryable=True)
    assert failed.status == "queued"
    jb2 = await queue.claim(session, executor="worker", owner="w", lease_seconds=30)
    final = await queue.fail(session, jb2.id, jb2.lease_token, {"code": "boom"}, retryable=True)
    assert final.status == "failed" and final.attempts == 2


async def test_cancel_queued_and_running(session) -> None:
    a, b = await make_jobs(session, 2)
    cancelled = await queue.cancel(session, a.id, actor_id="op")
    assert cancelled.status == "cancelled"
    running = await queue.claim(session, executor="worker", owner="w", lease_seconds=30)
    assert running.id == b.id
    await queue.cancel(session, b.id, actor_id="op")
    assert await queue.heartbeat(session, b.id, running.lease_token, lease_seconds=30) is True
    done = await queue.acknowledge_cancel(session, b.id, running.lease_token)
    assert done.status == "cancelled"


async def test_idempotency_key_returns_same_job_and_rejects_other_payload(session) -> None:
    j1, created = await queue.enqueue(session, kind="k", executor="worker", payload={"a": 1}, owner_id="x",
                                      project_id="prj_demo", idempotency_key="idem-1")
    j2, created2 = await queue.enqueue(session, kind="k", executor="worker", payload={"a": 1}, owner_id="x",
                                       project_id="prj_demo", idempotency_key="idem-1")
    assert created and not created2 and j1.id == j2.id
    with pytest.raises(ValueError):
        await queue.enqueue(session, kind="k", executor="worker", payload={"a": 2}, owner_id="x",
                            project_id="prj_demo", idempotency_key="idem-1")
