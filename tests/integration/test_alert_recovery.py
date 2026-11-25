# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Alert recovery needs a business success on the operation that failed (spec console-approval-clarity, R9).

Found on the lab host (GT-F001 runs 3-5): R10 alerts on ``GET /orders/1001`` were resolved by the
next ``/health`` 200 of the same service, ~18 s after firing, and the recovery gate then marked the
incident ``resolved`` while ``/orders/1001`` still failed. A health check is not a business success.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from ghosttrace.db.models import Alert, Event, Incident, Resource
from ghosttrace.incidents.detection import process_recoveries, sweep_incident_recovery
from tests.conftest import AUTH
from tests.integration.test_diagnosis import gt_f001_incident

pytestmark = [pytest.mark.pg, pytest.mark.integration]


@pytest.fixture(scope="session")
def lab_db(pg_server) -> str:  # type: ignore[no-untyped-def]
    return pg_server.create_database("gt_alert_recovery_lab")


async def _success(session, route: str, status: int = 200, n: int = 0, *, service: str = "order-api",  # type: ignore[no-untyped-def]
                   resource_id=None) -> Event:
    span = (await session.execute(select(Event).where(Event.type == "span.ended", Event.service == "order-api"))).scalars().first()
    ev = Event(event_id=f"recovery-probe-{route}-{status}-{n}-{service}", tenant_id=span.tenant_id, project_id=span.project_id,
               resource_id=resource_id or span.resource_id, resource_ref=span.resource_ref, type="span.ended", service=service,
               occurred_at=datetime.now(UTC), observed_at=datetime.now(UTC),
               payload={"span_kind": "server", "http_status": status, "url_path": route}, source="otel:order-api",
               provenance="observed", trace_id=f"{n:032x}")
    session.add(ev)
    await session.flush()
    return ev


async def _primary_alerts(session, inc) -> list[Alert]:  # type: ignore[no-untyped-def]
    incident = await session.get(Incident, __import__("uuid").UUID(inc["id"]))
    return list((await session.execute(select(Alert).where(Alert.fingerprint == incident.fingerprint,
                                                           Alert.parent_alert_id.is_(None)))).scalars())


async def test_a_health_check_does_not_recover_a_failing_route(api, session, lab_db, tmp_path, monkeypatch, settings) -> None:
    inc, *_ = await gt_f001_incident(api, session, lab_db, tmp_path, monkeypatch, settings)
    assert inc["workflow_status"] == "detected"
    await process_recoveries(session, [await _success(session, "/health")])
    await session.commit()
    assert all(a.state == "firing" for a in await _primary_alerts(session, inc))
    # The gate must not close the incident, and certainly not as "recovered on its own (transient)".
    assert await sweep_incident_recovery(session, now=datetime.now(UTC) + timedelta(seconds=600)) == []
    await session.commit()
    detail = (await api.get(f"/api/v1/incidents/{inc['id']}", headers=AUTH["viewer"])).json()
    assert detail["state"] != "resolved" and detail["workflow_status"] == "detected"


async def test_a_client_error_on_the_failing_route_is_not_a_recovery(api, session, lab_db, tmp_path, monkeypatch,
                                                                     settings) -> None:
    inc, *_ = await gt_f001_incident(api, session, lab_db, tmp_path, monkeypatch, settings)
    await process_recoveries(session, [await _success(session, "/orders/1001", status=404)])
    await session.commit()
    assert all(a.state == "firing" for a in await _primary_alerts(session, inc))


async def test_a_success_on_the_failing_route_recovers_and_names_it(api, session, lab_db, tmp_path, monkeypatch,
                                                                    settings) -> None:
    inc, *_ = await gt_f001_incident(api, session, lab_db, tmp_path, monkeypatch, settings)
    ok = await _success(session, "/orders/1001")
    await process_recoveries(session, [ok])
    await session.commit()
    alerts = await _primary_alerts(session, inc)
    assert alerts and all(a.state == "resolved" and a.ends_at == ok.occurred_at for a in alerts)
    assert all(a.annotations["recovery_route"] == "/orders/1001" and a.annotations["recovery_event_id"] == str(ok.id)
               for a in alerts)
    timeline = (await api.get(f"/api/v1/incidents/{inc['id']}/timeline", headers=AUTH["viewer"])).json()
    resolved = [i for i in timeline if i["kind"] == "alert" and " resolved" in i["title"]]
    assert all(i["title"].endswith("(success on /orders/1001)") for i in resolved)
    assert resolved and all(i["detail"]["recovered_by"] == "/orders/1001" for i in resolved)


async def test_the_redeployed_instance_recovers_the_service_but_another_service_does_not(
        api, session, lab_db, tmp_path, monkeypatch, settings) -> None:
    """Lab apply deploys the fix as a new container (a new instance identity, LayerTrace L10): its
    success on the failed route is the business recovery. The same route on another service is not."""
    inc, *_ = await gt_f001_incident(api, session, lab_db, tmp_path, monkeypatch, settings)
    alerts = await _primary_alerts(session, inc)
    old = await session.get(Resource, alerts[0].resource_id)
    now = datetime.now(UTC)
    new = Resource(tenant_id=old.tenant_id, project_id=old.project_id, kind=old.kind, provider=old.provider,
                   provider_instance=old.provider_instance, source_id=old.source_id + "-patched", display_name=old.display_name,
                   attributes={}, provenance="observed", first_seen=now, last_seen=now)
    session.add(new)
    await session.flush()
    await process_recoveries(session, [await _success(session, "/orders/1001", n=7, service="support-agent")])
    assert all(a.state == "firing" for a in alerts)
    ok = await _success(session, "/orders/1001", n=8, resource_id=new.id)
    await process_recoveries(session, [ok])
    await session.commit()
    assert all(a.state == "resolved" and a.annotations["recovery_resource_id"] == str(new.id)
               and a.annotations["recovery_service"] == "order-api" for a in alerts)
    assert all(a.resource_id == old.id for a in alerts)  # the alert keeps the instance that failed
