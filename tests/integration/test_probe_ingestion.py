# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Lab-host probe → GhostTrace, end to end without Docker.

The probe side is the vendored LayerTrace probe code (registration, discovery,
Docker event mapping, the SQLite outbox and its ACK rule); only the Docker
Engine API is replaced by recorded responses served through an httpx
MockTransport. The GhostTrace side is the real application on real
PostgreSQL. Running the probe against a real Docker daemon is RL-12 (NOT_RUN).
"""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
import pytest_asyncio
from pydantic import SecretStr
from sqlalchemy import select

from ghosttrace._vendor.layertrace.agents.vm_probe import identity as identity_module
from ghosttrace._vendor.layertrace.agents.vm_probe.__main__ import flush_outbox
from ghosttrace._vendor.layertrace.agents.vm_probe.config import ProbeConfig
from ghosttrace._vendor.layertrace.agents.vm_probe.discovery import (
    EventBackfill,
    discover,
    inventory_payload,
)
from ghosttrace._vendor.layertrace.agents.vm_probe.docker_client import DockerProxyClient
from ghosttrace._vendor.layertrace.agents.vm_probe.events import (
    build_event,
    container_event_payload,
    docker_event_id,
    docker_occurred_at,
)
from ghosttrace._vendor.layertrace.agents.vm_probe.identity import ProbeIdentity
from ghosttrace._vendor.layertrace.agents.vm_probe.spool import PRIORITY_HIGH, BoundedSpool
from ghosttrace._vendor.layertrace.workloads.demo_agent.events import build_task_event
from ghosttrace.config import Settings, set_settings
from ghosttrace.db.models import (
    Alert,
    AuditEvent,
    Event,
    Relationship,
    Resource,
    SourceStatus,
    TaskRun,
)
from ghosttrace.worker.main import drain
from tests.conftest import AUTH

pytestmark = [pytest.mark.pg, pytest.mark.integration]

REGISTRATION_SECRET = "test-probe-registration-secret-0123"
HOST = "lab-host-1"
CID_AGENT = "a1" * 32
CID_MCP = "b2" * 32


def _started(minutes_ago: int) -> str:
    """Docker's StartedAt format (nanosecond fraction, Z suffix)."""
    at = datetime.now(UTC) - timedelta(minutes=minutes_ago)
    return at.strftime("%Y-%m-%dT%H:%M:%S.%f") + "789Z"


class AppBridge(httpx.BaseTransport):
    """Lets the synchronous probe HTTP client call the in-process app on the test's event loop."""

    def __init__(self, app: Any, loop: asyncio.AbstractEventLoop) -> None:
        self._app, self._loop = app, loop

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        body = request.read()
        target = request.url.raw_path.decode()

        async def forward() -> tuple[int, list[tuple[bytes, bytes]], bytes]:
            transport = httpx.ASGITransport(app=self._app)
            async with httpx.AsyncClient(transport=transport, base_url="http://gt.test") as client:
                response = await client.request(request.method, target, headers=dict(request.headers), content=body)
                return response.status_code, response.headers.raw, response.content

        status, headers, content = asyncio.run_coroutine_threadsafe(forward(), self._loop).result(timeout=60)
        keep = [(k, v) for k, v in headers if k.lower() not in (b"content-length", b"content-encoding")]
        return httpx.Response(status, headers=keep, content=content, request=request)


class RecordedDocker:
    """Docker Engine API responses for labelled lab containers (read-only GET requests only)."""

    def __init__(self) -> None:
        self.containers: dict[str, dict[str, Any]] = {}
        self.events: list[dict[str, Any]] = []
        self.requests: list[httpx.Request] = []

    def add(self, cid: str, service: str, started: str) -> None:
        self.containers[cid] = {
            "Id": cid, "Name": f"/lab-{service}-1", "Created": started, "RestartCount": 0,
            "Image": "sha256:" + "c" * 64,
            "State": {"Status": "running", "StartedAt": started},
            "HostConfig": {"NanoCpus": 1_000_000_000, "Memory": 536_870_912},
            "Config": {"Labels": {"ghosttrace.lab": "true", "ghosttrace.service": service,
                                  "com.docker.compose.service": service}},
        }

    def die(self, cid: str, exit_code: int, at: datetime) -> None:
        nanos = int(at.timestamp() * 1_000_000_000)
        self.events.append({"Type": "container", "Action": "die", "time": nanos // 1_000_000_000, "timeNano": nanos,
                            "Actor": {"ID": cid, "Attributes": {"exitCode": str(exit_code), "image": "lab-image"}}})

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        assert request.method == "GET", "the probe must only read from Docker"
        path = request.url.path
        if path == "/containers/json":
            assert json.loads(request.url.params["filters"]) == {"label": ["ghosttrace.lab=true"]}
            return httpx.Response(200, json=[{"Id": cid} for cid in self.containers])
        if path.startswith("/containers/") and path.endswith("/json"):
            cid = path.split("/")[2]
            return httpx.Response(200, json=self.containers[cid]) if cid in self.containers else httpx.Response(404)
        if path == "/events":
            return httpx.Response(200, text="".join(json.dumps(e) + "\n" for e in self.events))
        return httpx.Response(404)

    def client(self) -> DockerProxyClient:
        client = DockerProxyClient("http://docker.invalid", container_label="ghosttrace.lab=true")
        client._client.close()
        client._client = httpx.Client(base_url="http://docker.invalid", transport=httpx.MockTransport(self.handler))
        return client


@pytest.fixture()
def probe_settings(settings: Settings) -> Iterator[Settings]:
    value = settings.model_copy(update={
        "ghosttrace_identity_authority": "probe",
        "probe_registration_secret": SecretStr(REGISTRATION_SECRET),
    })
    set_settings(value)
    yield value
    set_settings(settings)


@pytest_asyncio.fixture()
async def lab(engine, probe_settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[SimpleNamespace]:  # type: ignore[no-untyped-def]
    from ghosttrace.api.app import create_app
    from ghosttrace.wiring import set_container

    set_container(None)
    app = create_app()
    bridge = AppBridge(app, asyncio.get_running_loop())
    for key, value in {
        "LAYERTRACE_API": "http://gt.test", "PROBE_INSTALLATION_ID": "install-lab-host-1",
        "PROBE_VM_EXTERNAL_ID": HOST, "PROBE_REGISTRATION_SECRET": REGISTRATION_SECRET,
        "PROBE_STATE_DIR": str(tmp_path / "probe-state"), "PROBE_CONTAINER_LABEL": "ghosttrace.lab=true",
    }.items():
        monkeypatch.setenv(key, value)
    # Only the HTTP transport is swapped: registration still runs the vendored ProbeIdentity code.
    monkeypatch.setattr(identity_module, "httpx", SimpleNamespace(
        Client=lambda **kw: httpx.Client(transport=bridge, timeout=kw.get("timeout", 20))))
    docker = RecordedDocker()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://gt.test") as client:
        with httpx.Client(base_url="http://gt.test", transport=bridge) as probe_api:
            yield SimpleNamespace(api=client, probe_api=probe_api, docker=docker, config=ProbeConfig(),
                                  spool=BoundedSpool(max_bytes=1_000_000, max_seconds=600, path=tmp_path / "outbox.sqlite"))
    set_container(None)


async def _register(lab: SimpleNamespace) -> ProbeIdentity:
    identity = ProbeIdentity(lab.config)
    await asyncio.to_thread(identity.register)
    return identity


async def _inventory(lab: SimpleNamespace, identity: ProbeIdentity) -> httpx.Response:
    def run() -> httpx.Response:
        instances = discover(lab.docker.client(), HOST)
        return lab.probe_api.post(f"/api/v1/probes/{identity.probe_id}/inventory",
                                  json=inventory_payload(instances), headers=identity.auth_headers())

    return await asyncio.to_thread(run)


async def _collect_and_flush(lab: SimpleNamespace, identity: ProbeIdentity) -> int:
    """The probe main loop's event path: backfill → map → enqueue → flush with full-ACK check."""

    def run() -> int:
        backfill = EventBackfill(lab.spool)
        for raw in backfill.poll(lab.docker.client()):
            mapped = container_event_payload(raw)
            if mapped and raw.get("container_id"):
                event_type, payload = mapped
                lab.spool.enqueue(build_event(event_type=event_type, container_id=raw["container_id"], payload=payload,
                                              source=f"vm-probe:{HOST}", event_id=docker_event_id(raw),
                                              occurred_at=docker_occurred_at(raw)), priority=PRIORITY_HIGH)
        backfill.commit_cursor()
        return flush_outbox(lab.probe_api, identity, lab.spool)

    return await asyncio.to_thread(run)


async def _task(lab: SimpleNamespace, event_type: str, task_id: str, instance_id: str) -> dict[str, Any]:
    event = build_task_event(event_type, task_id, {"agent": "support"}, service="support-agent", instance_id=instance_id)
    response = await lab.api.post("/api/v1/events:batch", headers=AUTH["ingest"],
                                  json={"schema_version": "1.0", "events": [event]})
    assert response.status_code == 202, response.text
    return response.json()


async def test_probe_exit_interrupts_running_task_and_opens_incident(lab, session) -> None:  # type: ignore[no-untyped-def]
    started = _started(10)
    lab.docker.add(CID_AGENT, "support-agent", started)
    identity = await _register(lab)
    assert identity.probe_id and identity.credential
    assert Path(lab.config.credential_path).exists()

    response = await _inventory(lab, identity)
    assert response.status_code == 200, response.text
    assert response.json()["containers"] == 1 and response.json()["instances"] == 1

    instance_id = f"{CID_AGENT}@{started}"
    ack = await _task(lab, "task.started", "task-exit-1", instance_id)
    assert ack == {"accepted": 1, "duplicate": 0, "unresolved": 0, "rejected": 0}

    exit_at = datetime.now(UTC) + timedelta(seconds=1)
    lab.docker.die(CID_AGENT, 137, exit_at)
    assert await _collect_and_flush(lab, identity) == 1
    assert lab.spool.depth == 0
    # Retransmission of the same Docker event is acknowledged as a duplicate, never stored twice.
    assert await _collect_and_flush(lab, identity) == 1

    exits = (await session.execute(select(Event).where(Event.type == "container.exit"))).scalars().all()
    assert len(exits) == 1 and exits[0].resource_id is not None
    task = (await session.execute(select(TaskRun).where(TaskRun.task_id == "task-exit-1"))).scalar_one()
    assert (task.status, task.status_provenance, task.trigger_event_id) == ("interrupted", "inferred", exits[0].id)
    assert abs((task.ended_at - exit_at).total_seconds()) < 0.001
    alert = (await session.execute(select(Alert).where(Alert.source == "event"))).scalar_one()
    assert alert.rule_id == "R0" and alert.resource_id == exits[0].resource_id

    container = (await session.execute(select(Resource).where(Resource.kind == "container"))).scalar_one()
    host = (await session.execute(select(Resource).where(Resource.kind == "vm"))).scalar_one()
    assert (container.source_id, host.provider, host.source_id) == (CID_AGENT, "lab-host", HOST)
    edges = {r.type for r in (await session.execute(select(Relationship))).scalars().all()}
    assert {"contains", "runs", "instance_of"} <= edges
    assert all(r.method == "GET" for r in lab.docker.requests)

    # The rule engine sees the probe fact: R0 (process exit) is a candidate, and exit code 137
    # alone never yields a high-support R1 OOM (LayerTrace's counter-example, test_exit_137_without_oom).
    incidents = (await lab.api.get("/api/v1/incidents", headers=AUTH["viewer"])).json()["items"]
    assert len(incidents) == 1
    queued = await lab.api.post(f"/api/v1/incidents/{incidents[0]['id']}/diagnoses", json={"use_llm": False},
                                headers={**AUTH["operator"], "Idempotency-Key": "probe-exit-diagnosis-1"})
    assert queued.status_code == 202, queued.text
    assert (await drain())[0]["status"] == "succeeded"
    job = (await lab.api.get(f"/api/v1/jobs/{queued.json()['job_id']}", headers=AUTH["viewer"])).json()
    diagnosis = (await lab.api.get(f"/api/v1/diagnoses/{job['result']['diagnosis_id']}", headers=AUTH["viewer"])).json()
    rules = {c["rule_id"]: c for c in diagnosis["candidates"]}
    assert "R0" in rules, diagnosis["candidates"]
    assert rules.get("R1", {}).get("support_level") != "high"


async def test_probe_heartbeat_records_backlog_and_gaps(lab, session) -> None:  # type: ignore[no-untyped-def]
    identity = await _register(lab)
    gap = {"start": (datetime.now(UTC) - timedelta(minutes=2)).isoformat(), "end": datetime.now(UTC).isoformat()}
    response = await asyncio.to_thread(lab.probe_api.post, f"/api/v1/probes/{identity.probe_id}/heartbeat",
                                       json={"observed_at": datetime.now(UTC).isoformat(), "queue_depth": 4,
                                             "dropped_count": 2, "oldest_queued_at": None,
                                             "clock_offset_seconds": None, "gaps": [gap]},
                                       headers=identity.auth_headers())
    assert response.status_code == 204, response.text
    row = (await session.execute(select(SourceStatus).where(SourceStatus.source_type == "probe"))).scalar_one()
    assert (row.state, row.dropped_count, row.capabilities["queue_depth"]) == ("healthy", 2, 4)
    assert len(row.data_gaps) == 1
    assert identity.credential not in json.dumps(row.capabilities)  # only the SHA-256 is stored


async def test_late_identity_is_resolved_and_reprocessed_after_inventory(lab, session) -> None:  # type: ignore[no-untyped-def]
    started = _started(5)
    instance_id = f"{CID_MCP}@{started}"
    identity = await _register(lab)
    # With the probe as identity authority, telemetry never creates instances on its own.
    ack = await _task(lab, "task.started", "task-late-1", instance_id)
    assert ack["accepted"] == 1 and ack["unresolved"] == 1
    assert (await session.execute(select(TaskRun))).scalars().first() is None
    assert (await session.execute(select(Resource).where(Resource.kind == "service_instance"))).scalars().first() is None

    lab.docker.add(CID_MCP, "order-mcp", started)
    response = await _inventory(lab, identity)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["resolved_events"] == 1 and body["reprocessed_events"] == 1
    task = (await session.execute(select(TaskRun).where(TaskRun.task_id == "task-late-1"))).scalar_one()
    assert task.status == "running"


async def test_probe_credentials_are_scoped_and_revocable(lab, session) -> None:  # type: ignore[no-untyped-def]
    lab.docker.add(CID_AGENT, "support-agent", _started(3))
    identity = await _register(lab)
    headers = identity.auth_headers()

    # A probe credential is not an API credential, and a probe reports only for itself.
    assert (await lab.api.get("/api/v1/incidents", headers=headers)).status_code == 401
    other = await asyncio.to_thread(lab.probe_api.post, f"/api/v1/probes/{uuid.uuid4()}/events",
                                    json={"schema_version": "1.0", "events": []}, headers=headers)
    assert other.status_code == 403

    # An inventory naming a dependency outside this host's inventory is refused and rolled back.
    instances = await asyncio.to_thread(discover, lab.docker.client(), HOST)
    payload = inventory_payload(instances)
    payload["dependencies"] = [{"from_instance_id": payload["containers"][0]["instance_id"],
                                "to_instance_id": "f" * 64 + "@2026-01-01T00:00:00Z"}]
    refused = await asyncio.to_thread(lab.probe_api.post, f"/api/v1/probes/{identity.probe_id}/inventory",
                                      json=payload, headers=headers)
    assert refused.status_code == 422 and refused.json()["error"]["code"] == "unknown_dependency"
    assert (await session.execute(select(Resource).where(Resource.kind == "container"))).scalars().first() is None

    bad = await lab.api.post("/api/v1/probes:register", headers={"Authorization": "Bearer wrong-secret-0123456789"},
                             json={"installation_id": "x", "vm_ref": {"namespace": "zsvirt.vm", "external_id": HOST},
                                   "profile": "lightweight"})
    assert bad.status_code == 403

    assert (await lab.api.post(f"/api/v1/probes/{identity.probe_id}:revoke", headers=AUTH["viewer"])).status_code == 403
    assert (await lab.api.post(f"/api/v1/probes/{identity.probe_id}:revoke", headers=AUTH["admin"])).status_code == 204

    # After revocation uploads fail closed and the outbox keeps the event (no loss).
    lab.docker.die(CID_AGENT, 1, datetime.now(UTC))
    with pytest.raises(httpx.HTTPStatusError) as excinfo:
        await _collect_and_flush(lab, identity)
    assert excinfo.value.response.status_code == 401
    assert lab.spool.depth == 1
    beat = await asyncio.to_thread(lab.probe_api.post, f"/api/v1/probes/{identity.probe_id}/heartbeat",
                                   json={"observed_at": datetime.now(UTC).isoformat(), "queue_depth": 1,
                                         "dropped_count": 0}, headers=headers)
    assert beat.status_code == 403
    with pytest.raises(httpx.HTTPStatusError) as excinfo:  # a revoked installation cannot re-register itself
        await asyncio.to_thread(identity.register)
    assert excinfo.value.response.json()["error"]["code"] == "probe_revoked"
    actions = (await session.execute(select(AuditEvent.action).where(AuditEvent.entity_type == "probe"))).scalars().all()
    assert actions.count("probe.register") == 1 and actions.count("probe.revoke") == 1


async def test_probe_registration_is_closed_while_telemetry_owns_identities(api) -> None:  # type: ignore[no-untyped-def]
    response = await api.post("/api/v1/probes:register", headers={"Authorization": f"Bearer {REGISTRATION_SECRET}"},
                              json={"installation_id": "x", "vm_ref": {"namespace": "zsvirt.vm", "external_id": HOST},
                                    "profile": "lightweight"})
    assert response.status_code == 403 and response.json()["error"]["code"] == "registration_disabled"


async def test_operator_confirms_unresolved_identity(lab, session) -> None:  # type: ignore[no-untyped-def]
    started = _started(4)
    lab.docker.add(CID_AGENT, "support-agent", started)
    identity = await _register(lab)
    assert (await _inventory(lab, identity)).status_code == 200
    # Telemetry from an instance the probe has never named (e.g. a host outside the lab).
    ack = await _task(lab, "task.started", "task-orphan-1", "support-agent@host-b")
    assert ack["unresolved"] == 1

    listing = await lab.api.get("/api/v1/identities/unresolved", headers=AUTH["viewer"])
    assert listing.status_code == 200, listing.text
    body = listing.json()
    assert body["unresolved_events"] == 1
    item = body["identities"][0]
    assert (item["namespace"], item["external_id"], item["event_count"]) == ("otel.service_instance", "support-agent@host-b", 1)
    assert item["suggestions"] and all(s["confirmed"] is False for s in item["suggestions"])
    assert item["suggestions"][0]["kind"] == "service"
    assert item["suggestions"][0]["reason"] == "external ID contains the display name 'support-agent'"
    instance = (await session.execute(select(Resource).where(Resource.kind == "service_instance"))).scalar_one()
    assert [c["resource_id"] for c in item["candidates"]] == [str(instance.id)]
    # A suggestion is never applied on its own.
    assert (await session.execute(select(TaskRun))).scalars().first() is None

    payload = {"namespace": "otel.service_instance", "external_id": "support-agent@host-b", "resource_id": str(instance.id)}
    viewer = await lab.api.post("/api/v1/identities:reassociate", json=payload,
                                headers={**AUTH["viewer"], "Idempotency-Key": "reassoc-viewer-1"})
    assert viewer.status_code == 403
    no_key = await lab.api.post("/api/v1/identities:reassociate", json=payload, headers=AUTH["operator"])
    assert no_key.status_code == 400
    service = (await session.execute(select(Resource).where(Resource.kind == "service"))).scalar_one()
    wrong_kind = await lab.api.post("/api/v1/identities:reassociate", json={**payload, "resource_id": str(service.id)},
                                    headers={**AUTH["operator"], "Idempotency-Key": "reassoc-kind-1"})
    assert wrong_kind.status_code == 422 and wrong_kind.json()["error"]["code"] == "invalid_resource_kind"

    headers = {**AUTH["operator"], "Idempotency-Key": "reassoc-operator-1"}
    confirmed = await lab.api.post("/api/v1/identities:reassociate", json=payload, headers=headers)
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json() == {"reassociated_events": 1, "reprocessed_events": 1, "resource_id": str(instance.id)}
    replay = await lab.api.post("/api/v1/identities:reassociate", json=payload, headers=headers)
    assert replay.json() == confirmed.json()
    again = await lab.api.post("/api/v1/identities:reassociate", json=payload,
                               headers={**AUTH["operator"], "Idempotency-Key": "reassoc-operator-2"})
    assert again.status_code == 409

    task = (await session.execute(select(TaskRun).where(TaskRun.task_id == "task-orphan-1"))).scalar_one()
    assert task.service_instance_id == instance.id
    audit = (await session.execute(select(AuditEvent).where(AuditEvent.action == "identity.reassociate"))).scalar_one()
    assert audit.decision == "confirmed" and audit.details["events"] == 1
    remaining = (await lab.api.get("/api/v1/identities/unresolved", headers=AUTH["viewer"])).json()
    assert remaining == {"unresolved_events": 0, "identities": []}
