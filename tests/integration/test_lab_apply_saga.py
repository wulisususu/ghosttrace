# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Apply-to-lab saga (ADR-0013, P1-03): git and the database stay consistent across crashes.

A "crash" is simulated by running one saga step on its own session and rolling
that session back instead of committing, which is what the database sees when
the process dies after the git operation and before the commit. Runner results
are fed to the domain hook directly (code-path test, not a sandbox run).
"""

from __future__ import annotations

import subprocess
import uuid
from pathlib import Path

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import async_sessionmaker

from ghosttrace.approval import lab_apply
from ghosttrace.approval import service as approvals
from ghosttrace.db.models import Approval, Job, LabApply, PatchCandidate
from ghosttrace.lab.repository import LabRepo
from ghosttrace.runner.dispatch import RESULT_HOOKS
from ghosttrace.runner.protocol import RunnerResult
from ghosttrace.worker.main import drain
from tests.conftest import AUTH
from tests.integration.test_approval_and_lab import _approve, accepted_result, verified_patch
from tests.integration.test_runner_protocol import agent
from tests.support.attested import mark_attested

pytestmark = [pytest.mark.pg, pytest.mark.integration]
TARGET_FILE = "src/support_target/order_api/repository.py"


@pytest.fixture(scope="session")
def lab_db(pg_server) -> str:  # type: ignore[no-untyped-def]
    return pg_server.create_database("gt_lab_apply_saga")


def commit_count(repo: Path) -> int:
    out = subprocess.run(["git", "rev-list", "--count", "HEAD"], cwd=repo, capture_output=True, text=True, check=True)
    return int(out.stdout.strip())


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.autocrlf=false", *args],
                   cwd=repo, check=True, capture_output=True)


async def crash_after_step(engine, apply_id: str) -> str:  # type: ignore[no-untyped-def]
    """Run one step, then lose the database transaction (process died before commit)."""

    async with async_sessionmaker(engine, expire_on_commit=False)() as s:
        status = await lab_apply.advance_once(s, uuid.UUID(apply_id))
        await s.rollback()
    return status


async def step_and_commit(engine, apply_id: str) -> str:  # type: ignore[no-untyped-def]
    async with async_sessionmaker(engine, expire_on_commit=False)() as s:
        status = await lab_apply.advance_once(s, uuid.UUID(apply_id))
        await s.commit()
    return status


async def saga(session, apply_id: str) -> LabApply:  # type: ignore[no-untyped-def]
    row = await session.get(LabApply, uuid.UUID(apply_id))
    await session.refresh(row)
    return row  # type: ignore[no-any-return]


async def jobs(session, kind: str) -> list[Job]:  # type: ignore[no-untyped-def]
    return list((await session.execute(select(Job).where(Job.kind == kind))).scalars())


async def requested(api, session, lab_db, tmp_path, monkeypatch, settings, key: str):  # type: ignore[no-untyped-def]
    inc, patch, repo, faulty = await verified_patch(api, session, lab_db, tmp_path, monkeypatch, settings)
    approval = await _approve(api, patch, f"ap-{key}")
    r = await api.post(f"/api/v1/patches/{patch['id']}/apply-to-lab",
                       headers={**AUTH["approver"], "Idempotency-Key": f"apply-{key}"})
    assert r.status_code == 202, r.text
    return patch, approval, r.json(), repo.path, faulty


async def test_failed_request_transaction_leaves_nothing_in_git(api, session, lab_db, tmp_path, monkeypatch, settings) -> None:
    inc, patch, repo, faulty = await verified_patch(api, session, lab_db, tmp_path, monkeypatch, settings)
    approval = await _approve(api, patch, "ap-sg-tx-0001")
    before = commit_count(repo.path)
    p = await session.get(PatchCandidate, uuid.UUID(patch["id"]))
    _, apply, step_job_id = await approvals.apply_to_lab(session, p, actor_id="test-approver",
                                                         roles=frozenset({"approver"}), project_id="default")
    assert apply.status == "requested"
    assert LabRepo(repo.path).head() == faulty and commit_count(repo.path) == before  # no git in the request
    await session.rollback()  # the request transaction fails

    assert LabRepo(repo.path).head() == faulty and commit_count(repo.path) == before
    a = await session.get(Approval, uuid.UUID(approval["id"]))
    await session.refresh(a)
    assert a.status == "active" and a.consumed_at is None
    assert (await session.execute(select(LabApply))).scalars().all() == []
    assert await jobs(session, "lab.apply.advance") == [] and await jobs(session, "lab.apply_patch") == []
    # The approval is still usable.
    r = await api.post(f"/api/v1/patches/{patch['id']}/apply-to-lab",
                       headers={**AUTH["approver"], "Idempotency-Key": "apply-sg-tx-02"})
    assert r.status_code == 202 and r.json()["approval_id"] == approval["id"]


async def test_happy_path_commit_dispatch_and_audit(api, session, lab_db, tmp_path, monkeypatch, settings) -> None:
    patch, approval, accepted, repo, faulty = await requested(api, session, lab_db, tmp_path, monkeypatch, settings, "sg-ok-0001")
    row = await saga(session, accepted["apply_id"])
    assert row.status == "requested" and row.step_job_id == uuid.UUID(accepted["job_id"])
    assert LabRepo(repo).head() == faulty

    await drain()
    row = await saga(session, accepted["apply_id"])
    lab = LabRepo(repo)
    assert row.status == "dispatched" and row.applied_commit == lab.head()
    assert lab.parents(lab.head()) == [faulty] and lab.changed_files(faulty, lab.head()) == set(patch["files"])
    assert lab.trailers(lab.head())["GhostTrace-Lab-Apply"] == accepted["apply_id"]
    assert lab.trailers(lab.head())["GhostTrace-Patch-Digest"] == patch["diff_digest"]
    [runner_job] = await jobs(session, "lab.apply_patch")
    assert row.runner_job_id == runner_job.id and runner_job.payload["applied_commit"] == lab.head()
    assert runner_job.owner_id != "ghosttrace:lab-apply"  # attributed to the human who applied
    a = await session.get(Approval, uuid.UUID(approval["id"]))
    await session.refresh(a)
    assert a.status == "consumed" and a.consumed_by_job == runner_job.id

    detail = (await api.get(f"/api/v1/lab-applies/{accepted['apply_id']}", headers=AUTH["viewer"])).json()
    assert detail["status"] == "dispatched" and detail["lab"]["consistent"] is True
    assert [h["to"] for h in detail["history"]] == ["requested", "committed", "dispatched"]
    listed = (await api.get(f"/api/v1/patches/{patch['id']}/lab-applies", headers=AUTH["viewer"])).json()
    assert [x["id"] for x in listed] == [accepted["apply_id"]]
    assert (await api.get("/api/v1/audit/integrity", headers=AUTH["admin"])).json()["ok"] is True


async def test_crash_after_git_commit_is_adopted_not_repeated(api, session, engine, lab_db, tmp_path, monkeypatch, settings) -> None:
    patch, approval, accepted, repo, faulty = await requested(api, session, lab_db, tmp_path, monkeypatch, settings, "sg-cr-0001")
    before = commit_count(repo)
    assert await crash_after_step(engine, accepted["apply_id"]) == "committed"
    crashed_head = LabRepo(repo).head()
    assert crashed_head != faulty and commit_count(repo) == before + 1  # git kept the commit
    row = await saga(session, accepted["apply_id"])
    assert row.status == "requested" and row.applied_commit is None  # the database lost the step
    detail = (await api.get(f"/api/v1/lab-applies/{accepted['apply_id']}", headers=AUTH["viewer"])).json()
    assert detail["lab"]["consistent"] is True  # an own commit waiting to be adopted

    await drain()
    row = await saga(session, accepted["apply_id"])
    assert row.status == "dispatched" and row.applied_commit == crashed_head
    assert LabRepo(repo).head() == crashed_head and commit_count(repo) == before + 1  # no second commit
    assert row.history[1]["details"]["adopted"] is True
    assert len(await jobs(session, "lab.apply_patch")) == 1


async def test_crash_after_dispatch_creates_one_runner_job(api, session, engine, lab_db, tmp_path, monkeypatch, settings) -> None:
    patch, approval, accepted, repo, faulty = await requested(api, session, lab_db, tmp_path, monkeypatch, settings, "sg-dp-0001")
    assert await step_and_commit(engine, accepted["apply_id"]) == "committed"
    assert await crash_after_step(engine, accepted["apply_id"]) == "dispatched"
    assert await jobs(session, "lab.apply_patch") == []  # the enqueue died with the transaction
    assert (await saga(session, accepted["apply_id"])).status == "committed"

    await session.execute(update(Job).where(Job.id == uuid.UUID(accepted["job_id"])).values(status="dead"))
    await session.commit()
    assert await lab_apply.reconcile(session) == 1  # outbox step job was lost → re-queued
    await session.commit()
    await drain()
    row = await saga(session, accepted["apply_id"])
    [runner_job] = await jobs(session, "lab.apply_patch")
    assert row.status == "dispatched" and row.runner_job_id == runner_job.id and row.steps_scheduled == 2
    assert await step_and_commit(engine, accepted["apply_id"]) == "dispatched"  # no-op once dispatched
    assert len(await jobs(session, "lab.apply_patch")) == 1


async def test_interrupted_git_apply_is_reset_and_completed(api, session, lab_db, tmp_path, monkeypatch, settings) -> None:
    patch, approval, accepted, repo, faulty = await requested(api, session, lab_db, tmp_path, monkeypatch, settings, "sg-ia-0001")
    p = await session.get(PatchCandidate, uuid.UUID(patch["id"]))
    subprocess.run(["git", "-c", "core.autocrlf=false", "apply", "--index", "-"], cwd=repo, input=p.diff_text.encode(),
                   check=True, capture_output=True)  # crashed between `git apply --index` and `git commit`
    before = commit_count(repo)
    await drain()
    row = await saga(session, accepted["apply_id"])
    lab = LabRepo(repo)
    assert row.status == "dispatched" and commit_count(repo) == before + 1
    assert lab.parents(lab.head()) == [faulty] and lab.dirty_paths() == set()
    assert row.history[1]["details"]["reset_interrupted_apply"] is True


async def test_foreign_uncommitted_change_needs_attention_then_retry(api, session, lab_db, tmp_path, monkeypatch, settings) -> None:
    patch, approval, accepted, repo, faulty = await requested(api, session, lab_db, tmp_path, monkeypatch, settings, "sg-fa-0001")
    other = next(f for f in sorted(LabRepo(repo).regular_files()) if f not in patch["files"] and f.endswith(".py"))
    original = (repo / other).read_bytes()
    (repo / other).write_bytes(original + b"# local edit\n")
    await drain()
    row = await saga(session, accepted["apply_id"])
    assert row.status == "needs_attention" and row.attention_from == "requested"
    assert row.last_error["paths"] == [other] and LabRepo(repo).head() == faulty
    assert (repo / other).read_bytes() == original + b"# local edit\n"  # never discarded
    assert await jobs(session, "lab.apply_patch") == []

    (repo / other).write_bytes(original)  # a human cleaned up the lab repository
    viewer = await api.post(f"/api/v1/lab-applies/{accepted['apply_id']}/reconcile", headers=AUTH["operator"])
    assert viewer.status_code == 403
    r = await api.post(f"/api/v1/lab-applies/{accepted['apply_id']}/reconcile", headers=AUTH["approver"])
    assert r.status_code == 200 and r.json()["status"] == "requested", r.text
    again = await api.post(f"/api/v1/lab-applies/{accepted['apply_id']}/reconcile", headers=AUTH["approver"])
    assert again.status_code == 409 and again.json()["error"]["code"] == "invalid_state"
    await drain()
    assert (await saga(session, accepted["apply_id"])).status == "dispatched"


async def test_baseline_drift_before_commit_aborts_and_returns_the_patch(api, session, lab_db, tmp_path, monkeypatch, settings) -> None:
    patch, approval, accepted, repo, faulty = await requested(api, session, lab_db, tmp_path, monkeypatch, settings, "sg-bd-0001")
    (repo / "README.drift").write_text("drift\n")
    git(repo, "add", "README.drift")
    git(repo, "commit", "-qm", "drift")
    drift = LabRepo(repo).head()
    await drain()
    row = await saga(session, accepted["apply_id"])
    assert row.status == "aborted" and row.last_error["code"] == "baseline_changed"
    assert LabRepo(repo).head() == drift  # untouched
    assert await jobs(session, "lab.apply_patch") == []
    a = await session.get(Approval, uuid.UUID(approval["id"]))
    p = await session.get(PatchCandidate, uuid.UUID(patch["id"]))
    await session.refresh(a)
    await session.refresh(p)
    assert a.status == "revoked" and p.status == "proposed"
    detail = (await api.get(f"/api/v1/lab-applies/{accepted['apply_id']}", headers=AUTH["viewer"])).json()
    assert detail["lab"]["consistent"] is True


async def test_history_moved_past_own_commit_needs_attention(api, session, engine, lab_db, tmp_path, monkeypatch, settings) -> None:
    patch, approval, accepted, repo, faulty = await requested(api, session, lab_db, tmp_path, monkeypatch, settings, "sg-mv-0001")
    assert await crash_after_step(engine, accepted["apply_id"]) == "committed"
    own = LabRepo(repo).head()
    (repo / "README.later").write_text("later\n")
    git(repo, "add", "README.later")
    git(repo, "commit", "-qm", "someone committed on top")
    await drain()
    row = await saga(session, accepted["apply_id"])
    assert row.status == "needs_attention" and row.last_error["apply_commits"] == [own]
    assert await jobs(session, "lab.apply_patch") == []
    p = await session.get(PatchCandidate, uuid.UUID(patch["id"]))
    await session.refresh(p)
    assert p.status == "approved_for_lab"  # not silently given back: git holds this apply's commit


async def test_failed_apply_rollback_survives_a_crash(api, session, engine, lab_db, tmp_path, monkeypatch, settings) -> None:
    patch, approval, accepted, repo, faulty = await requested(api, session, lab_db, tmp_path, monkeypatch, settings, "sg-rb-0001")
    await drain()
    row = await saga(session, accepted["apply_id"])
    runner_job = await session.get(Job, row.runner_job_id)
    failed = RunnerResult(execution_mode="real", status="failed", error={"code": "health_check_failed"})
    await RESULT_HOOKS["lab.apply_patch"](session, runner_job, failed, None)
    await session.commit()
    row = await saga(session, accepted["apply_id"])
    assert row.status == "rollback_pending" and LabRepo(repo).head() == row.applied_commit  # hook did no git
    await RESULT_HOOKS["lab.apply_patch"](session, runner_job, failed, None)  # duplicate delivery
    await session.commit()
    assert len(await jobs(session, "lab.apply.advance")) == 2  # first step + one rollback step

    before = commit_count(repo)
    assert await crash_after_step(engine, accepted["apply_id"]) == "rolled_back"
    rollback = LabRepo(repo).head()
    assert commit_count(repo) == before + 1
    await drain()
    row = await saga(session, accepted["apply_id"])
    lab = LabRepo(repo)
    assert row.status == "rolled_back" and row.rollback_commit == rollback == lab.head()
    assert commit_count(repo) == before + 1 and row.history[-1]["details"]["adopted"] is True
    assert lab.tree(lab.head()) == lab.tree(faulty)
    assert 'row["shipping_status"]' in (repo / TARGET_FILE).read_text()
    p = await session.get(PatchCandidate, uuid.UUID(patch["id"]))
    await session.refresh(p)
    assert p.status == "failed" and p.risk["lab_apply"]["rollback_commit"] == rollback
    detail = (await api.get(f"/api/v1/lab-applies/{accepted['apply_id']}", headers=AUTH["viewer"])).json()
    assert detail["lab"]["consistent"] is True


async def test_reconcile_gives_up_after_bounded_attempts(api, session, lab_db, tmp_path, monkeypatch, settings) -> None:
    patch, approval, accepted, repo, faulty = await requested(api, session, lab_db, tmp_path, monkeypatch, settings, "sg-gu-0001")
    assert await lab_apply.reconcile(session) == 0  # the step job is still queued
    await session.execute(update(Job).where(Job.id == uuid.UUID(accepted["job_id"])).values(status="dead"))
    await session.execute(update(LabApply).where(LabApply.id == uuid.UUID(accepted["apply_id"]))
                          .values(step_attempts=lab_apply.MAX_STEP_ATTEMPTS))
    await session.commit()
    assert await lab_apply.reconcile(session) == 0
    await session.commit()
    row = await saga(session, accepted["apply_id"])
    assert row.status == "needs_attention" and row.last_error["reason"] == "step attempts exhausted"
    assert LabRepo(repo).head() == faulty


# ---------------------------------------------------------------- P1-04: staged acceptance (ADR-0014)


async def dispatched(api, session, lab_db, tmp_path, monkeypatch, settings, key: str):  # type: ignore[no-untyped-def]
    patch, approval, accepted, repo, faulty = await requested(api, session, lab_db, tmp_path, monkeypatch, settings, key)
    await drain()
    row = await saga(session, accepted["apply_id"])
    assert row.status == "dispatched", row.history
    job = await session.get(Job, row.runner_job_id)
    return patch, accepted, repo, faulty, job


async def audit_actions(session, entity_id: str) -> list[str]:  # type: ignore[no-untyped-def]
    from ghosttrace.db.models import AuditEvent

    rows = (await session.execute(select(AuditEvent.action).where(AuditEvent.entity_id == str(entity_id))
                                  .order_by(AuditEvent.seq))).scalars().all()
    return list(rows)


async def test_running_container_without_health_is_not_applied(api, session, lab_db, tmp_path, monkeypatch, settings) -> None:
    """The reported gap: a deployed, running container that never becomes healthy must not count."""

    patch, accepted, repo, faulty, job = await dispatched(api, session, lab_db, tmp_path, monkeypatch, settings, "sg-hv-0001")
    mark_attested(job)
    await RESULT_HOOKS["lab.apply_patch"](session, job, accepted_result(job, failing="health_verified"), None)
    await session.commit()
    row = await saga(session, accepted["apply_id"])
    assert [h["to"] for h in row.history][-2:] == ["deployed", "rollback_pending"]
    assert row.last_error["failed_stage"] == "health_verified" and row.last_error["recovery_ok"] is True
    report = row.acceptance["report"]
    assert [s["stage"] for s in report["stages"]] == ["deployed", "health_verified"]
    assert report["stages"][1]["ok"] is False and report["recovery"]["commit"] == faulty
    p = await session.get(PatchCandidate, uuid.UUID(patch["id"]))
    await session.refresh(p)
    assert p.status == "failed" and p.risk["lab_apply"]["failed_stage"] == "health_verified"

    await drain()  # git rollback step
    row = await saga(session, accepted["apply_id"])
    await session.refresh(p)
    assert row.status == "rolled_back" and LabRepo(repo).tree(LabRepo(repo).head()) == LabRepo(repo).tree(faulty)
    assert p.risk["lab_apply"]["service_recovered"] is True
    assert row.acceptance["report"]["stages"][1]["error"] == "health_verified check failed"  # evidence kept
    assert "lab_apply.service_not_recovered" not in await audit_actions(session, accepted["apply_id"])


async def test_business_failure_with_failed_recovery_is_flagged(api, session, lab_db, tmp_path, monkeypatch, settings) -> None:
    patch, accepted, repo, faulty, job = await dispatched(api, session, lab_db, tmp_path, monkeypatch, settings, "sg-br-0001")
    mark_attested(job)
    await RESULT_HOOKS["lab.apply_patch"](session, job, accepted_result(job, failing="business_recovered", recovered=False),
                                          None)
    await session.commit()
    row = await saga(session, accepted["apply_id"])
    assert [h["to"] for h in row.history][-3:] == ["deployed", "health_verified", "rollback_pending"]
    await drain()
    row = await saga(session, accepted["apply_id"])
    p = await session.get(PatchCandidate, uuid.UUID(patch["id"]))
    await session.refresh(p)
    assert row.status == "rolled_back" and p.status == "failed"
    assert p.risk["lab_apply"]["service_recovered"] is False and "NOT shown to be recovered" in p.risk["lab_apply"]["recovery"]
    assert "lab_apply.service_not_recovered" in await audit_actions(session, accepted["apply_id"])
    assert "business_recovered" not in [h["to"] for h in row.history]


async def test_unattested_real_success_is_not_accepted(api, session, lab_db, tmp_path, monkeypatch, settings) -> None:
    """ADR-0015: a complete, all-green report whose manifest was never verified proves nothing."""

    patch, accepted, repo, faulty, job = await dispatched(api, session, lab_db, tmp_path, monkeypatch, settings, "sg-ua-0001")
    await RESULT_HOOKS["lab.apply_patch"](session, job, accepted_result(job), None)
    await session.commit()
    row = await saga(session, accepted["apply_id"])
    assert row.status == "rollback_pending" and row.last_error["code"] == "acceptance_unproven"
    assert any("not attested" in p for p in row.last_error["problems"])
    assert not {"deployed", "health_verified", "business_recovered"} & {h["to"] for h in row.history}
    p = await session.get(PatchCandidate, uuid.UUID(patch["id"]))
    await session.refresh(p)
    assert p.status == "failed"


async def test_report_for_another_commit_is_not_accepted(api, session, lab_db, tmp_path, monkeypatch, settings) -> None:
    patch, accepted, repo, faulty, job = await dispatched(api, session, lab_db, tmp_path, monkeypatch, settings, "sg-oc-0001")
    mark_attested(job)
    good = accepted_result(job)
    assert good.acceptance is not None
    other = good.model_copy(update={"acceptance": good.acceptance.model_copy(update={"commit": faulty})})
    await RESULT_HOOKS["lab.apply_patch"](session, job, other, None)
    await session.commit()
    row = await saga(session, accepted["apply_id"])
    assert row.status == "rollback_pending" and any("different commit" in p for p in row.last_error["problems"])


async def test_simulated_acceptance_never_marks_business_recovered(api, session, lab_db, tmp_path, monkeypatch, settings) -> None:
    patch, accepted, repo, faulty, job = await dispatched(api, session, lab_db, tmp_path, monkeypatch, settings, "sg-sm-0001")
    runner = agent("r-apply-sim", caps=["simulated", "lab.apply_patch"])  # only this job, not the hook-fed ones
    assert (await runner.run_once())["status"] == "succeeded"
    row = await saga(session, accepted["apply_id"])
    assert row.status == "simulated" and row.acceptance["execution_mode"] == "simulated"
    assert [s["stage"] for s in row.acceptance["report"]["stages"]] == ["deployed", "health_verified", "business_recovered"]
    p = await session.get(PatchCandidate, uuid.UUID(patch["id"]))
    await session.refresh(p)
    assert p.status == "approved_for_lab"


async def test_dispatch_without_the_approved_verification_needs_attention(api, session, lab_db, tmp_path, monkeypatch,
                                                                          settings) -> None:
    patch, approval, accepted, repo, faulty = await requested(api, session, lab_db, tmp_path, monkeypatch, settings, "sg-nv-0001")
    await session.execute(update(Approval).where(Approval.id == uuid.UUID(approval["id"])).values(verification_id=None))
    await session.commit()
    await drain()
    row = await saga(session, accepted["apply_id"])
    assert row.status == "needs_attention" and row.attention_from == "committed"
    assert await jobs(session, "lab.apply_patch") == []
