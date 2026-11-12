# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Fault Lab inject/restore saga (ADR-0016): git and the database stay consistent across crashes.

A "crash" runs one saga step on its own session and rolls that session back
instead of committing, which is what the database sees when the process dies
after the git operation and before the commit. Runner results are fed to the
domain hooks directly (code-path test, not a sandbox run).
"""

from __future__ import annotations

import subprocess
import uuid
from pathlib import Path

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import async_sessionmaker

from ghosttrace.db.models import Job, LabExperiment
from ghosttrace.lab import experiments
from ghosttrace.lab.repository import LabRepo
from ghosttrace.projects import ensure_default_target
from ghosttrace.runner.dispatch import RESULT_HOOKS
from ghosttrace.runner.protocol import RunnerResult
from ghosttrace.worker.main import drain
from tests.conftest import AUTH
from tests.integration.test_repro_and_patch import FIX
from tests.integration.test_runner_protocol import agent

pytestmark = [pytest.mark.pg, pytest.mark.integration]
SOURCE = "src/support_target/order_api/repository.py"
OTHER = "pyproject.toml"


@pytest.fixture(scope="session")
def lab_db(pg_server) -> str:  # type: ignore[no-untyped-def]
    return pg_server.create_database("gt_lab_experiment_saga")


def commit_count(repo: Path) -> int:
    out = subprocess.run(["git", "rev-list", "--count", "HEAD"], cwd=repo, capture_output=True, text=True, check=True)
    return int(out.stdout.strip())


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.autocrlf=false", *args],
                   cwd=repo, check=True, capture_output=True)


def foreign_commit(repo: Path) -> str:
    with (repo / OTHER).open("a", encoding="utf-8") as fh:
        fh.write("# someone else\n")
    git(repo, "commit", "-q", "-am", "foreign change")
    return LabRepo(repo).head()


async def crash_after_step(engine, experiment_id: str) -> str:  # type: ignore[no-untyped-def]
    async with async_sessionmaker(engine, expire_on_commit=False)() as s:
        status = await experiments.advance_once(s, uuid.UUID(experiment_id))
        await s.rollback()
    return status


async def row(session, experiment_id: str) -> LabExperiment:  # type: ignore[no-untyped-def]
    e = await session.get(LabExperiment, uuid.UUID(experiment_id))
    await session.refresh(e)
    return e  # type: ignore[no-any-return]


async def jobs(session, kind: str) -> list[Job]:  # type: ignore[no-untyped-def]
    return list((await session.execute(select(Job).where(Job.kind == kind))).scalars())


async def start(api, key: str, scenario: str = "GT-F001") -> str:  # type: ignore[no-untyped-def]
    r = await api.post("/api/v1/lab/experiments", json={"scenario_id": scenario},
                       headers={**AUTH["operator"], "Idempotency-Key": key})
    assert r.status_code == 202, r.text
    return str(r.json()["resource_id"])


async def restore(api, experiment_id: str) -> dict:  # type: ignore[no-untyped-def,type-arg]
    r = await api.post(f"/api/v1/lab/experiments/{experiment_id}/restore", headers=AUTH["operator"])
    assert r.status_code == 200, r.text
    return r.json()  # type: ignore[no-any-return]


async def running(api, session, settings, key: str) -> tuple[str, Path, str, str]:  # type: ignore[no-untyped-def]
    eid = await start(api, key)
    repo = Path(settings.lab_repo_path)
    baseline = (await row(session, eid)).baseline_state["baseline_commit"]
    await drain()
    await agent(f"r-{key}").run_once()
    e = await row(session, eid)
    assert e.status == "running", e.history
    return eid, repo, baseline, e.inject_result["faulty_commit"]


async def test_failed_request_transaction_leaves_nothing_in_git(api, session, settings) -> None:
    target = await ensure_default_target(session)
    await session.commit()
    e = await experiments.start_experiment(session, target, "GT-F001", actor_id="test-operator", project_id="default")
    repo = Path(settings.lab_repo_path)
    head, count = LabRepo(repo).head(), commit_count(repo)
    assert e.status == "requested" and e.baseline_state["baseline_commit"] == head
    await session.rollback()  # the request transaction fails after the intent was recorded
    assert LabRepo(repo).head() == head and commit_count(repo) == count
    assert (await session.execute(select(LabExperiment))).scalars().all() == []
    assert await jobs(session, experiments.STEP_JOB_KIND) == [] and await jobs(session, "lab.inject_fault") == []
    # Nothing is left behind: the same fault can be requested again.
    assert (await row(session, await start(api, "sg-exp-tx-01"))).status == "requested"


async def test_crash_after_fault_commit_is_adopted_not_repeated(api, session, engine, settings) -> None:
    eid = await start(api, "sg-exp-fc-01")
    repo = Path(settings.lab_repo_path)
    before = commit_count(repo)
    assert await crash_after_step(engine, eid) == "fault_committed"
    crashed = LabRepo(repo).head()
    assert commit_count(repo) == before + 1 and (await row(session, eid)).status == "requested"
    assert LabRepo(repo).trailers(crashed)[experiments.TRAILER_EXPERIMENT] == eid
    await drain()
    e = await row(session, eid)
    assert e.status == "preparing" and e.inject_result["faulty_commit"] == crashed
    assert commit_count(repo) == before + 1  # no second fault commit
    assert e.history[1]["details"]["adopted"] is True
    [inject] = await jobs(session, "lab.inject_fault")
    assert inject.payload["lab_commit"] == crashed and e.inject_job_id == inject.id


async def test_crash_after_restore_commit_is_adopted_not_repeated(api, session, engine, settings) -> None:
    eid, repo, baseline, faulty = await running(api, session, settings, "sg-exp-rc-01")
    assert (await restore(api, eid))["status"] == "restore_requested"
    assert LabRepo(repo).head() == faulty  # the request did not touch git
    before = commit_count(repo)
    assert await crash_after_step(engine, eid) == "restore_committed"
    crashed = LabRepo(repo).head()
    assert commit_count(repo) == before + 1 and LabRepo(repo).tree(crashed) == LabRepo(repo).tree(baseline)
    await drain()
    e = await row(session, eid)
    assert e.status == "restoring" and e.restore_commit == crashed and commit_count(repo) == before + 1
    assert e.history[-2]["details"]["adopted"] is True
    [restore_job] = await jobs(session, "lab.restore_fault")
    assert restore_job.payload["lab_commit"] == crashed
    await agent("r-sg-exp-rc-02").run_once()
    assert (await row(session, eid)).status == "restored"


async def test_baseline_drift_before_fault_commit_fails_without_touching_git(api, session, settings) -> None:
    eid = await start(api, "sg-exp-dr-01")
    repo = Path(settings.lab_repo_path)
    drift = foreign_commit(repo)
    await drain()
    e = await row(session, eid)
    assert e.status == "failed" and e.failure_reason.startswith("baseline_changed")
    assert LabRepo(repo).head() == drift and await jobs(session, "lab.inject_fault") == []
    # A failed experiment with nothing changed is not live and has nothing to restore.
    assert (await restore(api, eid))["status"] == "failed"
    assert (await row(session, await start(api, "sg-exp-dr-02"))).status == "requested"


async def test_restore_never_discards_commits_it_did_not_make(api, session, settings) -> None:
    eid, repo, baseline, faulty = await running(api, session, settings, "sg-exp-fo-01")
    foreign = foreign_commit(repo)
    await restore(api, eid)
    await drain()
    e = await row(session, eid)
    assert e.status == "needs_attention" and e.attention_from == "restore_requested"
    assert LabRepo(repo).head() == foreign and "# someone else" in (repo / OTHER).read_text()
    assert await jobs(session, "lab.restore_fault") == []
    blocked = await api.post("/api/v1/lab/experiments", json={"scenario_id": "GT-F003"},
                             headers={**AUTH["operator"], "Idempotency-Key": "sg-exp-fo-02"})
    assert blocked.status_code == 409 and blocked.json()["error"]["code"] == "experiment_running"
    git(repo, "reset", "-q", "--hard", faulty)  # a human resolved the lab repository
    assert (await restore(api, eid))["status"] == "restore_requested"
    await drain()
    e = await row(session, eid)
    assert e.status == "restoring" and LabRepo(repo).tree(LabRepo(repo).head()) == LabRepo(repo).tree(baseline)


async def test_restore_after_an_applied_fix_needs_no_commit(api, session, settings) -> None:
    eid, repo, baseline, faulty = await running(api, session, settings, "sg-exp-fx-01")
    applied = LabRepo(repo).commit_patch(FIX, "apply patch (test)")  # the fix brings the baseline tree back
    before = commit_count(repo)
    await restore(api, eid)
    await drain()
    e = await row(session, eid)
    assert e.status == "restoring" and e.restore_commit is None and commit_count(repo) == before
    [restore_job] = await jobs(session, "lab.restore_fault")
    assert restore_job.payload["lab_commit"] == applied


async def test_inject_failure_restores_through_the_saga(api, session, settings) -> None:
    eid = await start(api, "sg-exp-if-01")
    repo = Path(settings.lab_repo_path)
    await drain()
    e = await row(session, eid)
    faulty, baseline = e.inject_result["faulty_commit"], e.baseline_state["baseline_commit"]
    job = await session.get(Job, e.inject_job_id)
    await RESULT_HOOKS["lab.inject_fault"](session, job, RunnerResult(execution_mode="simulated", status="failed",
                                                                      error={"code": "image_build_failed"}), None)
    await session.commit()
    e = await row(session, eid)
    assert e.status == "restore_requested" and e.failure_reason == "image_build_failed"
    assert LabRepo(repo).head() == faulty  # the hook did no git
    await drain()
    e = await row(session, eid)
    assert e.status == "restoring" and LabRepo(repo).tree(LabRepo(repo).head()) == LabRepo(repo).tree(baseline)


async def test_late_inject_result_never_reopens_a_restore(api, session, settings) -> None:
    eid = await start(api, "sg-exp-lt-01")
    await drain()
    assert (await restore(api, eid))["status"] == "restore_requested"
    e = await row(session, eid)
    job = await session.get(Job, e.inject_job_id)
    await RESULT_HOOKS["lab.inject_fault"](session, job, RunnerResult(execution_mode="simulated", status="succeeded",
                                                                      lab={"injected": True}), None)
    await session.commit()
    e = await row(session, eid)
    assert e.status == "restore_requested" and e.inject_result["late_result"] == "succeeded"


async def test_reconcile_requeues_a_lost_step_and_gives_up_after_bounded_attempts(api, session, settings) -> None:
    eid = await start(api, "sg-exp-re-01")
    e = await row(session, eid)
    await session.execute(update(Job).where(Job.id == e.step_job_id).values(status="dead"))
    await session.commit()
    assert await experiments.reconcile(session) == 1
    await session.commit()
    e = await row(session, eid)
    assert e.steps_scheduled == 2 and e.step_attempts == 2
    await drain()
    assert (await row(session, eid)).status == "preparing"

    await restore(api, eid)
    e = await row(session, eid)
    await session.execute(update(Job).where(Job.id == e.step_job_id).values(status="dead"))
    await session.execute(update(LabExperiment).where(LabExperiment.id == e.id)
                          .values(step_attempts=experiments.MAX_STEP_ATTEMPTS))
    await session.commit()
    assert await experiments.reconcile(session) == 0
    await session.commit()
    e = await row(session, eid)
    assert e.status == "needs_attention" and e.attention_from == "restore_requested"


async def test_failed_restore_check_is_restore_failed_with_the_checks(api, session, settings) -> None:
    """lab-reliability spec, requirement 1: restore_verified comes from the runner's checks."""
    eid, repo, baseline, faulty = await running(api, session, settings, "sg-exp-ck-01")
    await restore(api, eid)
    await drain()
    e = await row(session, eid)
    job = await session.get(Job, e.restore_job_id)
    checks = [{"name": "deployed", "ok": True, "detail": {}},
              {"name": "health", "ok": False, "detail": {"docker_health": "unhealthy"}}]
    failed = RunnerResult(execution_mode="real", status="failed", error={"code": "lab_check_failed", "check": "health"},
                          lab={"action": "lab.restore_fault", "checks": checks, "restore_verified": False})
    await RESULT_HOOKS["lab.restore_fault"](session, job, failed, None)
    await session.commit()
    e = await row(session, eid)
    assert e.status == "restore_failed" and e.failure_reason == "lab_check_failed: health"
    assert e.restore_evidence["checks"] == checks and e.restore_evidence["manual_steps"]
    # A new experiment is refused until the restore is resolved; the restore can be re-driven.
    blocked = await api.post("/api/v1/lab/experiments", json={"scenario_id": "GT-F003"},
                             headers={**AUTH["operator"], "Idempotency-Key": "sg-exp-ck-02"})
    assert blocked.status_code == 409
    assert (await restore(api, eid))["status"] == "restore_requested"


async def test_failed_inject_check_keeps_the_checks_and_restores(api, session, settings) -> None:
    eid = await start(api, "sg-exp-ck-03", scenario="GT-F003")
    await drain()
    e = await row(session, eid)
    job = await session.get(Job, e.inject_job_id)
    checks = [{"name": "fault_written", "ok": True, "detail": {}},
              {"name": "fault_active", "ok": False, "detail": {"lab_fault_active": False}}]
    failed = RunnerResult(execution_mode="real", status="failed", lab={"checks": checks},
                          error={"code": "lab_check_failed", "check": "fault_active"})
    await RESULT_HOOKS["lab.inject_fault"](session, job, failed, None)
    await session.commit()
    e = await row(session, eid)
    assert e.status == "restore_requested" and e.failure_reason == "lab_check_failed: fault_active"
    assert e.inject_result["checks"] == checks


async def test_restore_after_a_rolled_back_apply_restores_the_baseline(api, session, settings) -> None:
    """Found on the lab host (RL-13): a failed apply's rollback commit carries the fault tree again;
    the restore must treat it like the fault commit instead of stopping in needs_attention."""
    eid, repo, baseline, faulty = await running(api, session, settings, "sg-exp-rb-01")
    lab = LabRepo(repo)
    lab.commit_patch(FIX, "apply patch (test)")
    rollback = lab.restore_tree(faulty, "rollback failed apply of patch (test)")
    assert lab.tree(rollback) == lab.tree(faulty) and rollback != faulty
    await restore(api, eid)
    await drain()
    e = await row(session, eid)
    assert e.status == "restoring", e.history
    assert lab.tree(lab.head()) == lab.tree(baseline) and e.restore_commit == lab.head()
    assert e.history[-2]["details"]["lab_head"] == rollback
