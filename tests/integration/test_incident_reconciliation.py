# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Historical incident workflows reconciled with their evidence (spec incident-workflow-reconciliation).

The shapes come from the lab host (audit 2026-11-25): the recovery gate resolved incidents whose repair stopped at
``awaiting_approval`` / ``patch_proposed``; some alerts were closed by business successes of other runs, some by
``/health`` under the rule before fb2fdb0. Runner results are fed to the domain hooks (code-path tests).
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, update

from ghosttrace.db.models import (
    Alert,
    Approval,
    AuditEvent,
    Event,
    Incident,
    IncidentTransition,
    Job,
    LabExperiment,
    PatchCandidate,
    Target,
)
from ghosttrace.incidents.detection import process_recoveries, sweep_incident_recovery
from tests.conftest import AUTH
from tests.integration.test_alert_recovery import _success
from tests.integration.test_approval_and_lab import _approve, verified_patch

pytestmark = [pytest.mark.pg, pytest.mark.integration]

LATER = timedelta(seconds=120)
PLAN = "/api/v1/reconciliation/incidents"
APPLY = "/api/v1/reconciliation/incidents:apply"


@pytest.fixture(scope="session")
def lab_db(pg_server) -> str:  # type: ignore[no-untyped-def]
    return pg_server.create_database("gt_reconcile_lab")


@pytest.fixture(autouse=True)
def no_quiet_period(monkeypatch):  # type: ignore[no-untyped-def]
    """The 1 h quiet period protects live work on the host; a test's records are seconds old."""
    from ghosttrace.incidents import reconciliation

    monkeypatch.setattr(reconciliation, "QUIET_PERIOD", timedelta(0))


async def repair(api, session, lab_db, tmp_path, monkeypatch, settings):  # type: ignore[no-untyped-def]
    """``verified_patch`` feeds the runner results to the domain hooks directly; the queue rows are then finished
    the way the runner's result post finishes them, so that only the work a test starts counts as active."""
    out = await verified_patch(api, session, lab_db, tmp_path, monkeypatch, settings)
    await session.execute(update(Job).where(Job.status.not_in(("succeeded", "failed", "cancelled", "dead")))
                          .values(status="succeeded", finished_at=datetime.now(UTC)))
    await session.commit()
    return out


async def _alerts(session, incident_id: str) -> list[Alert]:  # type: ignore[no-untyped-def]
    inc = await session.get(Incident, uuid.UUID(incident_id))
    return list((await session.execute(select(Alert).where(Alert.fingerprint == inc.fingerprint))).scalars())


async def _gate(session, incident_id: str) -> Incident:  # type: ignore[no-untyped-def]
    await sweep_incident_recovery(session, now=datetime.now(UTC) + LATER)
    await session.commit()
    session.expire_all()
    inc = await session.get(Incident, uuid.UUID(incident_id))
    assert inc is not None and inc.state == "resolved", inc and inc.state
    return inc


async def business_recovered(session, inc_id: str, n: int = 1) -> Incident:  # type: ignore[no-untyped-def]
    """Every alert resolved by a success of its own operation, then the gate: the route (GET /orders/1001) and the
    agent's and MCP server's get_order call in one trace (tool success + linked server span, ADR-0017)."""
    route = await _success(session, "/orders/1001", n=n)
    common = {"tenant_id": route.tenant_id, "project_id": route.project_id, "resource_id": route.resource_id,
              "observed_at": datetime.now(UTC), "provenance": "observed", "trace_id": f"{n + 1000:032x}"}
    tool_ok = [Event(event_id=f"rec-mcp-get-order-{n}", type="span.ended", occurred_at=datetime.now(UTC),
                     service="order-mcp", source="otel:order-mcp",
                     payload={"span_kind": "server", "http_status": 200, "tool_name": "get_order"}, **common),
               Event(event_id=f"rec-agent-get-order-{n}", type="tool.succeeded", occurred_at=datetime.now(UTC),
                     service="support-agent", source="agent:support-agent", payload={"tool_name": "get_order"}, **common)]
    session.add_all(tool_ok)
    await session.flush()
    await process_recoveries(session, [route, *tool_ok])
    await session.commit()
    assert all(a.state == "resolved" for a in await _alerts(session, inc_id))
    return await _gate(session, inc_id)


async def legacy_health_recovered(session, inc_id: str) -> Incident:  # type: ignore[no-untyped-def]
    """What the rule before fb2fdb0 recorded: the next /health 200 of the instance closed the alert."""
    health = await _success(session, "/health", n=9)
    for alert in await _alerts(session, inc_id):
        alert.state, alert.ends_at = "resolved", health.occurred_at
        alert.annotations = {**(alert.annotations or {}), "recovery_route": "/health", "recovery_event_id": str(health.id)}
    await session.commit()
    return await _gate(session, inc_id)


async def experiment(session, commit: str, *, status: str = "restored", verified: bool = True,  # type: ignore[no-untyped-def]
                     scenario: str = "GT-F001", ended: datetime | None = None) -> LabExperiment:
    target = (await session.execute(select(Target))).scalar_one()
    now = datetime.now(UTC)
    exp = LabExperiment(target_id=target.id, scenario_id=scenario, ttl_seconds=1800, status=status,
                        deadline=now + timedelta(minutes=30), execution_mode="real", created_by="operator",
                        inject_result={"faulty_commit": commit}, restore_reason="manual restore",
                        restore_requested_by="operator",
                        restore_evidence={"restore_verified": verified, "attested": verified},
                        ended_at=ended if status == "restored" else None)
    session.add(exp)
    await session.commit()
    return exp


async def plan(api) -> dict:  # type: ignore[no-untyped-def,type-arg]
    r = await api.get(PLAN, headers=AUTH["operator"])
    assert r.status_code == 200, r.text
    return r.json()  # type: ignore[no-any-return]


def item(p: dict, inc_id: str) -> dict:  # type: ignore[type-arg]
    return next(i for i in p["incidents"] if i["incident_id"] == inc_id)


async def apply(api, digest: str, key: str, who: str = "admin"):  # type: ignore[no-untyped-def]
    return await api.post(APPLY, headers={**AUTH[who], "Idempotency-Key": key}, json={"plan_digest": digest})


async def last_transition(session, inc_id: str) -> IncidentTransition:  # type: ignore[no-untyped-def]
    return (await session.execute(select(IncidentTransition).where(IncidentTransition.incident_id == uuid.UUID(inc_id))
                                  .order_by(IncidentTransition.created_at.desc()).limit(1))).scalar_one()


async def test_rb_natural_recovery_is_resolved_and_says_it_was_not_this_patch(api, session, lab_db, tmp_path,
                                                                             monkeypatch, settings) -> None:
    inc, patch, repo, faulty = await repair(api, session, lab_db, tmp_path, monkeypatch, settings)
    assert (await business_recovered(session, inc["id"])).workflow_status == "awaiting_approval"  # what the host shows
    detail = (await api.get(f"/api/v1/incidents/{inc['id']}", headers=AUTH["viewer"])).json()
    assert detail["recovery"]["evidence"] == "business" and detail["recovery"]["attribution"] == "natural"
    fixes_before = (await api.get("/api/v1/overview", headers=AUTH["viewer"])).json()["verified_fixes"]

    p = await plan(api)
    it = item(p, inc["id"])
    assert (it["klass"], it["action"], it["attribution"]) == ("RB", "resolved", "natural"), (it["reason"], it["alerts"])
    assert "not by a patch of this incident" in it["reason"] and "natural recovery" in it["reason"]
    r = await apply(api, p["plan_digest"], "rec-rb-0001")
    assert r.status_code == 200, r.text
    session.expire_all()
    done = await session.get(Incident, uuid.UUID(inc["id"]))
    assert (done.state, done.workflow_status) == ("resolved", "resolved")
    t = await last_transition(session, inc["id"])
    assert t.actor_id == "ghosttrace:reconcile" and t.basis["class"] == "RB" and t.basis["requested_by"] == "admin"
    assert t.basis["plan_digest"] == p["plan_digest"] and all(a["evidence"] == "business" for a in t.basis["alerts"])
    p2 = (await session.get(PatchCandidate, uuid.UUID(patch["id"])))
    assert p2.status == "proposed"  # the patch was never applied, and reconciliation does not pretend it was
    assert (await api.get("/api/v1/overview", headers=AUTH["viewer"])).json()["verified_fixes"] == fixes_before
    audit = (await api.get("/api/v1/audit/integrity", headers=AUTH["viewer"])).json()
    assert audit["ok"] is True
    timeline = (await api.get(f"/api/v1/incidents/{inc['id']}/timeline", headers=AUTH["viewer"])).json()
    assert "awaiting_approval → resolved" in {i["title"] for i in timeline if i["kind"] == "transition"}


async def test_rb_during_another_run_is_attributed_to_it(api, session, lab_db, tmp_path, monkeypatch, settings) -> None:
    inc, patch, repo, faulty = await repair(api, session, lab_db, tmp_path, monkeypatch, settings)
    other = str((await experiment(session, "0" * 40, status="running", scenario="GT-F002")).id)
    await business_recovered(session, inc["id"], n=2)
    it = item(await plan(api), inc["id"])
    assert (it["klass"], it["attribution"]) == ("RB", "other_run"), it["reason"]
    assert f"experiment {other[:8]}" in it["reason"]
    detail = (await api.get(f"/api/v1/incidents/{inc['id']}", headers=AUTH["viewer"])).json()
    assert detail["recovery"]["attribution"] == "other_run"


async def test_rb_after_a_rejected_patch_is_resolved(api, session, lab_db, tmp_path, monkeypatch, settings) -> None:
    inc, patch, repo, faulty = await repair(api, session, lab_db, tmp_path, monkeypatch, settings)
    rej = await api.post(f"/api/v1/patches/{patch['id']}/approvals", headers={**AUTH["approver"], "Idempotency-Key": "rec-rej-01"},
                         json={"decision": "rejected", "patch_digest": patch["diff_digest"], "patch_version": patch["version"]})
    assert rej.status_code == 201, rej.text
    inc_row = await business_recovered(session, inc["id"], n=3)
    assert inc_row.workflow_status == "patch_proposed"
    p = await plan(api)
    assert item(p, inc["id"])["action"] == "resolved"
    assert (await apply(api, p["plan_digest"], "rec-rej-0002")).status_code == 200
    session.expire_all()
    assert (await session.get(Incident, uuid.UUID(inc["id"]))).workflow_status == "resolved"


async def test_rh_legacy_health_closure_with_verified_restore_is_cancelled_never_resolved(
        api, session, lab_db, tmp_path, monkeypatch, settings) -> None:
    inc, patch, repo, faulty = await repair(api, session, lab_db, tmp_path, monkeypatch, settings)
    await legacy_health_recovered(session, inc["id"])
    detail = (await api.get(f"/api/v1/incidents/{inc['id']}", headers=AUTH["viewer"])).json()
    assert detail["recovery"]["evidence"] == "health_check_legacy" and detail["recovery"]["attribution"] is None

    p = await plan(api)  # no restore recorded yet: not enough to say what removed the fault
    it = item(p, inc["id"])
    assert it["action"] is None and it["reason"].startswith("needs review")
    exp = await experiment(session, faulty, ended=datetime.now(UTC))
    p = await plan(api)
    it = item(p, inc["id"])
    assert (it["klass"], it["action"]) == ("RH", "cancelled"), it
    assert "not evidence of business recovery" in it["reason"] and str(exp.id)[:8] in it["reason"]
    assert (await apply(api, p["plan_digest"], "rec-rh-00001")).status_code == 200
    session.expire_all()
    done = await session.get(Incident, uuid.UUID(inc["id"]))
    assert (done.state, done.workflow_status) == ("resolved", "cancelled")  # state is the record; not rewritten
    t = await last_transition(session, inc["id"])
    assert t.basis["class"] == "RH" and t.basis["experiments"][0]["restore_verified"] is True


async def test_rh_with_an_unverified_restore_is_left_for_review(api, session, lab_db, tmp_path, monkeypatch,
                                                               settings) -> None:
    inc, patch, repo, faulty = await repair(api, session, lab_db, tmp_path, monkeypatch, settings)
    await legacy_health_recovered(session, inc["id"])
    await experiment(session, faulty, verified=False, ended=datetime.now(UTC))
    it = item(await plan(api), inc["id"])
    assert it["action"] is None and "no verified, attested restore" in it["reason"]


@pytest.mark.parametrize("busy", ["approval", "verification", "experiment"])
async def test_active_work_is_never_reconciled(busy, api, session, lab_db, tmp_path, monkeypatch, settings) -> None:  # type: ignore[no-untyped-def]
    inc, patch, repo, faulty = await repair(api, session, lab_db, tmp_path, monkeypatch, settings)
    if busy == "approval":
        await _approve(api, patch, "rec-busy-ap-1")
    elif busy == "verification":
        r = await api.post(f"/api/v1/patches/{patch['id']}/verifications",
                           headers={**AUTH["operator"], "Idempotency-Key": "rec-busy-vf-1"})
        assert r.status_code == 202, r.text
    else:
        await experiment(session, faulty, status="running")
    await business_recovered(session, inc["id"], n=4)
    it = item(await plan(api), inc["id"])
    assert it["action"] is None and it["reason"].startswith("active work"), it


async def test_recent_changes_wait_for_the_quiet_period(api, session, lab_db, tmp_path, monkeypatch, settings) -> None:
    from ghosttrace.incidents import reconciliation

    inc, patch, repo, faulty = await repair(api, session, lab_db, tmp_path, monkeypatch, settings)
    await business_recovered(session, inc["id"], n=5)
    monkeypatch.setattr(reconciliation, "QUIET_PERIOD", timedelta(hours=1))
    it = item(await plan(api), inc["id"])
    assert it["action"] is None and it["reason"].startswith("changed recently"), it["reason"]


async def test_a_post_mortem_investigation_is_left_to_the_people_doing_it(api, session, lab_db, tmp_path, monkeypatch,
                                                                         settings) -> None:
    inc, patch, repo, faulty = await repair(api, session, lab_db, tmp_path, monkeypatch, settings)
    await business_recovered(session, inc["id"], n=13)
    first = await plan(api)
    assert (await apply(api, first["plan_digest"], "rec-pm-00001")).status_code == 200  # resolved / resolved
    version = (await api.get(f"/api/v1/incidents/{inc['id']}", headers=AUTH["viewer"])).json()["row_version"]
    r = await api.post(f"/api/v1/incidents/{inc['id']}/transitions", headers=AUTH["operator"],
                       json={"to_status": "investigating", "reason": "post-mortem", "expected_version": version})
    assert r.status_code == 200, r.text
    it = item(await plan(api), inc["id"])
    assert it["action"] is None and "post-mortem" in it["reason"], it["reason"]


async def test_an_orphaned_approved_patch_returns_to_proposed_with_audit(api, session, lab_db, tmp_path, monkeypatch,
                                                                        settings) -> None:
    """GT-F001 run 7's shape: approved_for_lab, its only approval revoked by the apply-time baseline check."""
    inc, patch, repo, faulty = await repair(api, session, lab_db, tmp_path, monkeypatch, settings)
    await _approve(api, patch, "rec-orph-ap-1")
    await session.execute(update(Approval).values(status="revoked"))  # the 2026-11-23 revoke left the patch as is
    await session.commit()
    p = await plan(api)
    assert [x["patch_id"] for x in p["patches"]] == [patch["id"]] and p["counts"]["patches_to_proposed"] == 1
    assert (await apply(api, p["plan_digest"], "rec-orph-001")).status_code == 200
    session.expire_all()
    assert (await session.get(PatchCandidate, uuid.UUID(patch["id"]))).status == "proposed"
    row = (await session.execute(select(AuditEvent).where(AuditEvent.action == "patch.reconciled"))).scalar_one()
    assert row.entity_id == patch["id"] and row.details["approvals"][0]["status"] == "revoked"


async def test_the_plan_is_read_only(api, session, lab_db, tmp_path, monkeypatch, settings) -> None:
    inc, patch, repo, faulty = await repair(api, session, lab_db, tmp_path, monkeypatch, settings)
    await business_recovered(session, inc["id"], n=6)

    async def snapshot() -> tuple:  # type: ignore[type-arg]
        session.expire_all()
        return ((await session.execute(select(func.max(AuditEvent.seq)))).scalar_one(),
                (await session.execute(select(func.count(IncidentTransition.id)))).scalar_one(),
                (await session.get(Incident, uuid.UUID(inc["id"]))).row_version)

    before = await snapshot()
    first, second = await plan(api), await plan(api)
    assert await snapshot() == before and first["plan_digest"] == second["plan_digest"]


async def test_apply_is_idempotent_and_a_second_plan_is_empty(api, session, lab_db, tmp_path, monkeypatch,
                                                             settings) -> None:
    inc, patch, repo, faulty = await repair(api, session, lab_db, tmp_path, monkeypatch, settings)
    await business_recovered(session, inc["id"], n=7)
    p = await plan(api)
    first = await apply(api, p["plan_digest"], "rec-idem-001")
    replay = await apply(api, p["plan_digest"], "rec-idem-001")
    assert first.status_code == replay.status_code == 200 and first.json() == replay.json()
    count = (await session.execute(select(func.count(IncidentTransition.id)))).scalar_one()
    again = await apply(api, p["plan_digest"], "rec-idem-002")  # a new key: the records moved on
    assert again.status_code == 409 and again.json()["error"]["code"] == "plan_changed"
    assert all(i["incident_id"] != inc["id"] for i in (await plan(api))["incidents"])
    assert (await session.execute(select(func.count(IncidentTransition.id)))).scalar_one() == count


async def test_concurrent_applies_one_wins_the_other_writes_nothing(api, session, lab_db, tmp_path, monkeypatch,
                                                                   settings) -> None:
    inc, patch, repo, faulty = await repair(api, session, lab_db, tmp_path, monkeypatch, settings)
    await business_recovered(session, inc["id"], n=8)
    p = await plan(api)
    a, b = await asyncio.gather(apply(api, p["plan_digest"], "rec-conc-001"), apply(api, p["plan_digest"], "rec-conc-002"))
    assert sorted((a.status_code, b.status_code)) == [200, 409], (a.text, b.text)
    rows = (await session.execute(select(IncidentTransition).where(
        IncidentTransition.incident_id == uuid.UUID(inc["id"]), IncidentTransition.actor_id == "ghosttrace:reconcile"))).scalars().all()
    assert len(rows) == 1


async def test_a_reopen_after_the_plan_invalidates_it(api, session, lab_db, tmp_path, monkeypatch, settings) -> None:
    inc, patch, repo, faulty = await repair(api, session, lab_db, tmp_path, monkeypatch, settings)
    await business_recovered(session, inc["id"], n=10)
    p = await plan(api)
    await session.execute(update(Incident).where(Incident.id == uuid.UUID(inc["id"])).values(state="open", resolved_at=None))
    await session.commit()
    r = await apply(api, p["plan_digest"], "rec-reopen-01")
    assert r.status_code == 409 and r.json()["error"]["code"] == "plan_changed"
    session.expire_all()
    assert (await session.get(Incident, uuid.UUID(inc["id"]))).workflow_status == "awaiting_approval"


async def test_only_a_person_with_admin_applies_and_operators_only_read(api, session, lab_db, tmp_path, monkeypatch,
                                                                       settings) -> None:
    inc, patch, repo, faulty = await repair(api, session, lab_db, tmp_path, monkeypatch, settings)
    await business_recovered(session, inc["id"], n=11)
    p = await plan(api)
    for who in ("operator", "approver", "viewer"):
        assert (await apply(api, p["plan_digest"], f"rec-role-{who}", who)).status_code == 403
    assert (await api.get(PLAN, headers=AUTH["viewer"])).status_code == 403
    missing_key = await api.post(APPLY, headers=AUTH["admin"], json={"plan_digest": p["plan_digest"]})
    assert missing_key.status_code == 400


async def test_reconcile_edges_are_closed_to_everyone_else(api, session, lab_db, tmp_path, monkeypatch, settings) -> None:
    from ghosttrace.incidents import workflow

    inc, patch, repo, faulty = await repair(api, session, lab_db, tmp_path, monkeypatch, settings)
    row = await business_recovered(session, inc["id"], n=12)
    version = row.row_version
    with pytest.raises(workflow.TransitionError):
        await workflow.transition(session, row, "resolved", actor_id="operator", reason="x", reconcile=True)
    with pytest.raises(workflow.TransitionError):  # reconciliation only closes (resolved / cancelled)
        await workflow.transition(session, row, "patch_proposed", actor_id="ghosttrace:reconcile", reason="x", reconcile=True)
    await session.rollback()
    manual = await api.post(f"/api/v1/incidents/{inc['id']}/transitions", headers=AUTH["operator"],
                            json={"to_status": "resolved", "reason": "looks fine", "expected_version": version})
    assert manual.status_code == 422
