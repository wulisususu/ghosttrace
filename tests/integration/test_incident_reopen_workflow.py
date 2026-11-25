# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""A reopened incident's workflow follows the recovery gate (GT-F002 run 4, 2026-11-24).

The agent's R3 incident (same fingerprint as in run 3) was reopened by run 4's fault (resolved -> investigating).
The gate resolved it again after the fix, but the workflow stayed ``investigating``: the sweep only finished the
workflow from ``detected`` or ``awaiting_approval``. The workflow now follows when the investigation began before
the recovery, and only the gate can resolve a workflow (no manual ``-> resolved``).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update

from ghosttrace._vendor.layertrace.apps.control_plane.incidents.recovery import evaluate_recovery
from ghosttrace.db.models import Incident, IncidentTransition
from ghosttrace.incidents.detection import sweep_incident_recovery
from tests.conftest import AUTH
from tests.integration.test_incident_detection import push
from tests.integration.test_mcp_recovery_evidence import push_events_first, refused_server
from tests.support.target_harness import target_harness, tool_then_answer

pytestmark = [pytest.mark.pg, pytest.mark.integration]

LATER = timedelta(seconds=120)


@pytest.fixture(scope="session")
def lab_db(pg_server) -> str:  # type: ignore[no-untyped-def]
    return pg_server.create_database("gt_reopen_workflow_lab")


async def fail_once(api, session, target, n: int) -> None:  # type: ignore[no-untyped-def]
    working = target.mcp
    target.mcp = refused_server(target)
    r = await target.chat(tool_then_answer("track_shipping", {"order_id": 1001}), "where is it?", session=f"sess-f{n}")
    assert r["status"] == "failed"
    await push_events_first(api, target)
    await session.commit()
    target.mcp = working


async def succeed_once(api, session, target, n: int) -> None:  # type: ignore[no-untyped-def]
    r = await target.chat(tool_then_answer("track_shipping", {"order_id": 1001}), "and now?", session=f"sess-s{n}")
    assert r["status"] == "succeeded"
    await push(api, target)
    await session.commit()


async def incident(session, category: str) -> Incident:  # type: ignore[no-untyped-def]
    session.expire_all()
    return (await session.execute(select(Incident).where(Incident.category == category))).scalar_one()


async def last_transition(session, incident_id: uuid.UUID) -> IncidentTransition:  # type: ignore[no-untyped-def]
    return (await session.execute(select(IncidentTransition).where(IncidentTransition.incident_id == incident_id)
                                  .order_by(IncidentTransition.created_at.desc()).limit(1))).scalar_one()


async def resolved_then_reopened(api, session, target) -> uuid.UUID:  # type: ignore[no-untyped-def]
    await fail_once(api, session, target, 1)
    await succeed_once(api, session, target, 1)
    await sweep_incident_recovery(session, now=datetime.now(UTC) + LATER)
    await session.commit()
    first = await incident(session, "tool.failure")  # the agent's R3 incident, as in runs 3 and 4
    assert (first.state, first.workflow_status) == ("resolved", "resolved")
    await fail_once(api, session, target, 2)  # same fingerprint fires again
    reopened = await incident(session, "tool.failure")
    assert (reopened.state, reopened.workflow_status) == ("open", "investigating")
    t = await last_transition(session, reopened.id)
    assert (t.from_status, t.to_status, t.actor_id) == ("resolved", "investigating", "ghosttrace:detector")
    return reopened.id


async def test_a_reopened_incident_workflow_resolves_with_the_gate(api, session, lab_db, tmp_path, settings) -> None:
    async with target_harness(lab_db, tmp_path) as target:
        incident_id = await resolved_then_reopened(api, session, target)
        # Not before its alerts recovered: the gate holds and so does the workflow.
        assert incident_id not in await sweep_incident_recovery(session, now=datetime.now(UTC) + LATER)
        await session.commit()
        assert (await incident(session, "tool.failure")).workflow_status == "investigating"

        await succeed_once(api, session, target, 2)
        assert incident_id in await sweep_incident_recovery(session, now=datetime.now(UTC) + LATER)
        await session.commit()
        inc = await incident(session, "tool.failure")
        assert (inc.state, inc.workflow_status) == ("resolved", "resolved")
        t = await last_transition(session, incident_id)
        assert (t.from_status, t.to_status, t.actor_id) == ("investigating", "resolved", "ghosttrace:recovery")
        assert t.basis["reopened"] is True and "reopened" in t.reason
    detail = (await api.get(f"/api/v1/incidents/{incident_id}", headers=AUTH["viewer"])).json()
    assert (detail["state"], detail["workflow_status"]) == ("resolved", "resolved")


async def test_an_incident_left_investigating_by_the_gate_is_synced(api, session, lab_db, tmp_path, settings) -> None:
    """The run 4 record's shape: the gate resolved the incident, the workflow stayed investigating."""
    async with target_harness(lab_db, tmp_path) as target:
        incident_id = await resolved_then_reopened(api, session, target)
        await succeed_once(api, session, target, 2)
        inc = await incident(session, "tool.failure")
        assert await evaluate_recovery(session, inc, now=datetime.now(UTC) + LATER)  # the vendored gate alone
        await session.commit()
        inc = await incident(session, "tool.failure")
        assert (inc.state, inc.workflow_status) == ("resolved", "investigating")
        assert incident_id in await sweep_incident_recovery(session, now=datetime.now(UTC) + LATER)
        await session.commit()
        assert (await incident(session, "tool.failure")).workflow_status == "resolved"


async def test_only_the_gate_resolves_a_workflow(api, session, lab_db, tmp_path, settings) -> None:
    from ghosttrace.incidents import workflow

    async with target_harness(lab_db, tmp_path) as target:
        incident_id = await resolved_then_reopened(api, session, target)
        inc = await incident(session, "tool.failure")
        # The API never offers a manual "resolved" (schema), and no internal caller can skip the gate either.
        manual = await api.post(f"/api/v1/incidents/{incident_id}/transitions", headers=AUTH["operator"],
                                json={"to_status": "resolved", "reason": "looks fine", "expected_version": inc.row_version})
        assert manual.status_code == 422
        with pytest.raises(workflow.TransitionError, match="recovery gate"):
            await workflow.transition(session, inc, "resolved", actor_id="ghosttrace:test", reason="skip the gate")
        await session.rollback()
        assert (await incident(session, "tool.failure")).workflow_status == "investigating"


async def test_an_investigation_started_after_recovery_is_left_alone(api, session, lab_db, tmp_path, settings) -> None:
    async with target_harness(lab_db, tmp_path) as target:
        await fail_once(api, session, target, 1)
        await succeed_once(api, session, target, 1)
        await sweep_incident_recovery(session, now=datetime.now(UTC) + LATER)
        await session.commit()
        inc = await incident(session, "tool.failure")
        assert (inc.state, inc.workflow_status) == ("resolved", "resolved")
        # The gate's clock above ran 120 s ahead (stable window); put the recovery in the past, where it happened.
        await session.execute(update(Incident).where(Incident.id == inc.id)
                              .values(resolved_at=datetime.now(UTC) - timedelta(seconds=1)))
        await session.commit()
    # An operator reopens the investigation of an incident that had already recovered.
    r = await api.post(f"/api/v1/incidents/{inc.id}/transitions", headers=AUTH["operator"],
                       json={"to_status": "investigating", "reason": "post-mortem", "expected_version": inc.row_version})
    assert r.status_code == 200
    await sweep_incident_recovery(session, now=datetime.now(UTC) + LATER)
    await session.commit()
    after = await incident(session, "tool.failure")
    assert (after.state, after.workflow_status) == ("resolved", "investigating")
