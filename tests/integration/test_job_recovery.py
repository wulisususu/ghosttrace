# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Job recovery (spec ``job-recovery-hardening``): cancellation, lost leases, timeouts and dead runner jobs.

Worker tests register throw-away handlers and drive the real ``run_once`` against PostgreSQL. A
handler's "side effect" is an ``llm_usage`` row written in the handler session (it must commit
only together with the job completion); a "model call" row is written in its own session, the way
``rca/llm.py`` records usage, and must survive any rollback.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ghosttrace.db.models import (
    Job,
    LabApply,
    LabExperiment,
    LLMUsage,
    PatchCandidate,
    Reproduction,
)
from ghosttrace.db.session import session_scope
from ghosttrace.jobs import queue
from ghosttrace.runner import dispatch
from ghosttrace.runner.protocol import RunnerResult
from ghosttrace.worker import main as worker
from ghosttrace.worker import sweeps
from ghosttrace.worker.handlers import HANDLERS, PermanentJobError
from tests.conftest import AUTH

pytestmark = [pytest.mark.pg, pytest.mark.integration]
KIND = "test.recovery"


@pytest.fixture(scope="session")
def lab_db(pg_server) -> str:  # type: ignore[no-untyped-def]
    return pg_server.create_database("gt_job_recovery")


@pytest.fixture()
def fast_lease(settings, monkeypatch):  # type: ignore[no-untyped-def]
    monkeypatch.setattr(settings, "worker_lease_seconds", 5)  # heartbeat every ~1.7 s
    return settings


def usage(session: AsyncSession, job: Job, purpose: str) -> None:
    session.add(LLMUsage(job_id=job.id, purpose=purpose, profile="test", model="test", outcome="ok"))


async def model_call(job: Job) -> None:
    async with session_scope() as s:  # own transaction, like LLMClient._record
        usage(s, job, "model_call")


async def rows(session: AsyncSession, purpose: str) -> int:
    return int((await session.execute(select(func.count(LLMUsage.id)).where(LLMUsage.purpose == purpose))).scalar_one())


async def enqueue(session: AsyncSession, *, timeout: int = 60, attempts: int = 3) -> Job:
    job, _ = await queue.enqueue(session, kind=KIND, executor="worker", payload={}, owner_id="test-operator",
                                 project_id="default", timeout_seconds=timeout, max_attempts=attempts)
    await session.commit()
    return job


async def fresh(session: AsyncSession, job_id: uuid.UUID) -> Job:
    job = await session.get(Job, job_id, populate_existing=True)
    assert job is not None
    return job


def register(monkeypatch: pytest.MonkeyPatch, fn: Any) -> None:
    monkeypatch.setitem(HANDLERS, KIND, fn)


# ================================================================== worker: cancellation and leases
async def test_cancel_while_running_stops_the_handler_and_commits_nothing(session, fast_lease, monkeypatch) -> None:
    started, stopped = asyncio.Event(), asyncio.Event()

    async def handler(s: AsyncSession, job: Job) -> dict[str, Any]:
        usage(s, job, "side_effect")
        await s.flush()
        await model_call(job)
        started.set()
        try:
            await asyncio.sleep(8)
        except asyncio.CancelledError:
            stopped.set()
            raise
        return {"done": True}

    register(monkeypatch, handler)
    job = await enqueue(session)
    run = asyncio.create_task(worker.run_once())
    await asyncio.wait_for(started.wait(), 5)
    await queue.cancel(session, job.id, actor_id="test-operator")
    await session.commit()
    summary = await asyncio.wait_for(run, 6)

    assert summary["status"] == "cancelled" and stopped.is_set()
    final = await fresh(session, job.id)
    assert final.status == "cancelled" and final.result is None and final.lease_token is None
    assert await rows(session, "side_effect") == 0  # the handler's work was rolled back
    assert await rows(session, "model_call") == 1  # the usage ledger (daily caps) survives


async def test_lost_lease_stops_the_handler_and_leaves_the_job_to_its_new_owner(session, fast_lease, monkeypatch) -> None:
    started, stopped = asyncio.Event(), asyncio.Event()

    async def handler(s: AsyncSession, job: Job) -> dict[str, Any]:
        usage(s, job, "side_effect")
        await s.flush()
        started.set()
        try:
            await asyncio.sleep(8)
        except asyncio.CancelledError:
            stopped.set()
            raise
        return {"done": True}

    register(monkeypatch, handler)
    job = await enqueue(session)
    run = asyncio.create_task(worker.run_once())
    await asyncio.wait_for(started.wait(), 5)
    # Another worker reclaimed the job after this one's lease expired.
    await session.execute(update(Job).where(Job.id == job.id).values(lease_owner="worker:other", lease_token="f" * 32))
    await session.commit()
    summary = await asyncio.wait_for(run, 6)  # must not raise LeaseLost

    assert summary["status"] == "lease_lost" and stopped.is_set()
    final = await fresh(session, job.id)
    assert final.status == "running" and final.lease_owner == "worker:other" and final.lease_token == "f" * 32
    assert await rows(session, "side_effect") == 0


async def test_completion_after_the_lease_moved_commits_nothing(session, fast_lease, monkeypatch) -> None:
    """The handler finished, but its lease went to another worker first: no double work, no crash."""

    async def handler(s: AsyncSession, job: Job) -> dict[str, Any]:
        usage(s, job, "side_effect")
        await s.flush()
        async with session_scope() as other:
            await other.execute(update(Job).where(Job.id == job.id).values(lease_owner="worker:other",
                                                                          lease_token="e" * 32))
        return {"done": True}

    register(monkeypatch, handler)
    job = await enqueue(session)
    summary = await worker.run_once()

    assert summary is not None and summary["status"] == "lease_lost"
    final = await fresh(session, job.id)
    assert final.status == "running" and final.lease_owner == "worker:other" and final.result is None
    assert await rows(session, "side_effect") == 0


async def test_success_commits_the_work_and_the_completion_together(session, fast_lease, monkeypatch) -> None:
    async def handler(s: AsyncSession, job: Job) -> dict[str, Any]:
        usage(s, job, "side_effect")
        return {"done": True}

    register(monkeypatch, handler)
    job = await enqueue(session)
    assert (await worker.run_once() or {})["status"] == "succeeded"
    final = await fresh(session, job.id)
    assert final.status == "succeeded" and final.result == {"done": True}
    assert await rows(session, "side_effect") == 1


async def test_timeout_rolls_back_and_retries_until_failed(session, fast_lease, monkeypatch) -> None:
    async def handler(s: AsyncSession, job: Job) -> dict[str, Any]:
        usage(s, job, "side_effect")
        await s.flush()
        await asyncio.sleep(5)
        return {"done": True}

    register(monkeypatch, handler)
    job = await enqueue(session, timeout=1, attempts=2)
    first = await worker.run_once()
    assert first is not None and first["status"] == "queued" and first["code"] == "TimeoutError"
    second = await worker.run_once()
    assert second is not None and second["status"] == "failed"
    final = await fresh(session, job.id)
    assert final.status == "failed" and final.attempts == 2 and final.error["code"] == "TimeoutError"
    assert await rows(session, "side_effect") == 0


async def test_permanent_error_rolls_back_partial_work_without_retry(session, fast_lease, monkeypatch) -> None:
    async def handler(s: AsyncSession, job: Job) -> dict[str, Any]:
        usage(s, job, "side_effect")
        await s.flush()
        raise PermanentJobError("bad_input", "refused")

    register(monkeypatch, handler)
    job = await enqueue(session)
    summary = await worker.run_once()
    assert summary is not None and summary["status"] == "failed" and summary["code"] == "bad_input"
    final = await fresh(session, job.id)
    assert final.status == "failed" and final.attempts == 1
    assert await rows(session, "side_effect") == 0


# ================================================================== runner jobs that end without a report
async def lose_runner(session: AsyncSession, job_id: uuid.UUID) -> None:
    """A runner claimed the job on its last attempt and died: the lease is past due."""

    job = await fresh(session, job_id)
    await session.execute(update(Job).where(Job.id == job_id).values(
        status="running", attempts=job.max_attempts, lease_owner="runner:gone", lease_token="d" * 32,
        lease_expires_at=datetime.now(UTC) - timedelta(seconds=5)))
    await session.commit()


async def test_dead_apply_job_rolls_the_lab_back(api, session, lab_db, tmp_path, monkeypatch, settings) -> None:
    from ghosttrace.lab.repository import LabRepo
    from tests.integration.test_lab_apply_saga import requested, saga

    patch, approval, accepted, repo, faulty = await requested(api, session, lab_db, tmp_path, monkeypatch, settings,
                                                              "jr-apply-01")
    await worker.drain()
    row = await saga(session, accepted["apply_id"])
    assert row.status == "dispatched"
    await lose_runner(session, row.runner_job_id)

    out = await sweeps.run_all()  # the periodic sweep, not a runner claim, notices it
    assert out["runner_jobs_dead_lettered"] == 1
    job = await fresh(session, row.runner_job_id)
    assert job.status == "dead" and job.result == {"result_hook": "delivered", "status": "dead"}
    row = await saga(session, accepted["apply_id"])
    assert row.status == "rollback_pending"
    await worker.drain()
    row = await saga(session, accepted["apply_id"])
    lab = LabRepo(repo)
    assert row.status == "rolled_back" and lab.tree(lab.head()) == lab.tree(faulty)
    p = await session.get(PatchCandidate, uuid.UUID(patch["id"]))
    await session.refresh(p)
    assert p.status == "failed"

    # Delivered once: a second sweep does nothing, and a late report from the dead runner is refused.
    assert (await sweeps.run_all())["runner_jobs_dead_lettered"] == 0
    with pytest.raises(queue.LeaseLost):
        await dispatch.record_result(session, job, "d" * 32,
                                     RunnerResult(execution_mode="real", status="succeeded", lab={"deployed": True}))
    await session.rollback()
    assert (await saga(session, accepted["apply_id"])).status == "rolled_back"


async def test_dead_inject_job_fails_the_experiment_and_restores(api, session, settings) -> None:
    from tests.integration.test_lab_experiment_saga import row, start

    eid = await start(api, "jr-inject-01")
    await worker.drain()
    e = await row(session, eid)
    assert e.status == "preparing"
    await lose_runner(session, e.inject_job_id)

    assert (await sweeps.run_all())["runner_jobs_dead_lettered"] == 1
    e = await row(session, eid)
    assert e.status == "restore_requested" and e.failure_reason == "lease_expired"
    await worker.drain()
    assert (await row(session, eid)).status == "restoring"


async def test_dead_and_cancelled_reproduction_jobs_are_blocked_once(api, session, lab_db, tmp_path, monkeypatch,
                                                                     settings) -> None:
    from tests.integration.test_repro_and_patch import diagnosed

    inc, *_ = await diagnosed(api, session, lab_db, tmp_path, monkeypatch, settings)
    r1 = await api.post(f"/api/v1/incidents/{inc['id']}/reproductions", json={},
                        headers={**AUTH["operator"], "Idempotency-Key": "jr-repro-0001"})
    assert r1.status_code == 202, r1.text
    [repro] = (await session.execute(select(Reproduction))).scalars().all()
    [job] = (await session.execute(select(Job).where(Job.kind == "repro.run"))).scalars().all()

    # An operator cancels the queued runner job: nothing will ever report on it.
    assert (await api.post(f"/api/v1/jobs/{job.id}/cancel", headers=AUTH["operator"])).status_code == 200
    assert (await sweeps.run_all())["runner_jobs_dead_lettered"] == 1
    await session.refresh(repro)
    assert repro.status == "failed" and repro.result == "blocked"
    assert (await fresh(session, job.id)).result == {"result_hook": "delivered", "status": "cancelled"}
    assert (await sweeps.run_all())["runner_jobs_dead_lettered"] == 0


async def test_dead_verification_job_is_blocked_never_verified(api, session, lab_db, tmp_path, monkeypatch,
                                                              settings) -> None:
    from ghosttrace.db.models import Incident, VerificationRun
    from tests.integration.test_approval_and_lab import real_env, real_replays
    from tests.integration.test_repro_and_patch import FIX, diagnosed
    from tests.support.attested import mark_attested

    inc, diag, *_ = await diagnosed(api, session, lab_db, tmp_path, monkeypatch, settings)
    repro = await api.post(f"/api/v1/incidents/{inc['id']}/reproductions", json={},
                           headers={**AUTH["operator"], "Idempotency-Key": "jr-verify-r01"})
    rjob = await fresh(session, uuid.UUID(repro.json()["job_id"]))
    manifest = rjob.payload["manifest"]
    mark_attested(rjob)
    await dispatch.RESULT_HOOKS["repro.run"](session, rjob, RunnerResult(
        execution_mode="real", status="succeeded", runs=real_replays(manifest)[:int(manifest["runs"])],
        environment=real_env(manifest["source_commit"], manifest.get("lock_digest"))), None)
    await session.commit()
    patch = (await api.post(f"/api/v1/diagnoses/{diag['id']}/patches/manual", headers=AUTH["operator"],
                            json={"diff": FIX, "rationale": "reviewed fix"})).json()
    v = await api.post(f"/api/v1/patches/{patch['id']}/verifications",
                       headers={**AUTH["operator"], "Idempotency-Key": "jr-verify-v01"})
    assert v.status_code == 202, v.text
    vjob_id = uuid.UUID(v.json()["job_id"])
    await lose_runner(session, vjob_id)

    assert (await sweeps.run_all())["runner_jobs_dead_lettered"] == 1
    [run] = (await session.execute(select(VerificationRun).execution_options(populate_existing=True))).scalars().all()
    assert run.result == "BLOCKED" and run.verified is False and "dead" in run.reasons[0]
    incident = await session.get(Incident, uuid.UUID(inc["id"]), populate_existing=True)
    assert incident is not None and incident.workflow_status == "patch_proposed"


async def test_endpoint_delivered_failures_are_not_delivered_again(session, settings, monkeypatch) -> None:
    from ghosttrace.projects import ensure_default_target

    calls: list[str] = []

    async def hook(s: AsyncSession, job: Job, result: RunnerResult | None, error: dict[str, Any] | None) -> None:
        calls.append(job.status)

    monkeypatch.setitem(dispatch.RESULT_HOOKS, "lab.health_check", hook)
    target = await ensure_default_target(session)
    job, _ = await queue.enqueue(session, kind="lab.health_check", executor="runner", payload={},
                                 owner_id="test-operator", project_id="default", target_id=target.id, max_attempts=1)
    await session.commit()
    claimed = await queue.claim(session, executor="runner", owner="runner:r1", lease_seconds=30)
    assert claimed is not None and claimed.id == job.id
    await dispatch.record_failure(session, claimed, claimed.lease_token or "", {"code": "boom"}, retryable=False)
    await session.commit()
    assert calls == ["failed"]
    assert (await sweeps.run_all())["runner_jobs_dead_lettered"] == 0
    assert calls == ["failed"]
    assert (await fresh(session, job.id)).result == {"result_hook": "delivered", "status": "failed"}


async def test_apply_saga_rows_stay_consistent_after_the_sweep(session) -> None:
    """Sanity: with nothing to do the sweep reports zero and touches no saga."""

    out = await sweeps.run_all()
    assert out["runner_jobs_dead_lettered"] == 0
    assert (await session.execute(select(func.count(LabApply.id)))).scalar_one() == 0
    assert (await session.execute(select(func.count(LabExperiment.id)))).scalar_one() == 0


async def test_cancel_with_a_stale_view_of_a_claimed_job_requests_cancellation(session) -> None:
    """The caller read the job while queued; a worker claimed it since. Cancel must not fake 'before start'."""

    job = await enqueue(session)  # cached as queued in this session
    async with session_scope() as other:
        claimed = await queue.claim(other, executor="worker", owner="worker:w1", lease_seconds=30, kinds=[KIND])
        assert claimed is not None
    cancelled = await queue.cancel(session, job.id, actor_id="test-operator")
    assert cancelled.status == "running" and cancelled.cancel_requested is True


async def test_a_reused_key_for_another_job_is_409_not_500(api, session, lab_db, tmp_path, monkeypatch, settings) -> None:
    """Found on the lab host 2026-11-22: the request replay record had expired, the job kept its key."""

    from ghosttrace.db.models import IdempotencyRecord
    from tests.integration.test_diagnosis import gt_f001_incident

    inc, *_ = await gt_f001_incident(api, session, lab_db, tmp_path, monkeypatch, settings)
    headers = {**AUTH["operator"], "Idempotency-Key": "drv-rehearsal-ai-1-diag"}
    first = await api.post(f"/api/v1/incidents/{inc['id']}/diagnoses", json={"use_llm": False}, headers=headers)
    assert first.status_code == 202
    await session.execute(IdempotencyRecord.__table__.delete())  # the request-level record expired
    await session.commit()
    again = await api.post(f"/api/v1/incidents/{inc['id']}/diagnoses", json={"use_llm": True, "force": True},
                           headers=headers)
    assert again.status_code == 409, again.text
    assert again.json()["error"]["code"] == "idempotency_key_reused"
    jobs = (await session.execute(select(Job).where(Job.kind == "diagnosis.run"))).scalars().all()
    assert len(jobs) == 1  # nothing new was queued
