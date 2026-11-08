# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""OTLP export towards GhostTrace carries the ingest token (the endpoint rejects anonymous spans)."""

from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

from pydantic import SecretStr
from support_target.common import telemetry
from support_target.config import TargetSettings


def test_otlp_headers_follow_the_ingest_token() -> None:
    assert TargetSettings(ghosttrace_token=None).otlp_headers() == {}
    token = "test-ingest-token-0123456789"
    assert TargetSettings(ghosttrace_token=SecretStr(token)).otlp_headers() == {"Authorization": f"Bearer {token}"}


def test_exported_spans_carry_the_ingest_token() -> None:
    """Real OTLP/HTTP export to a local listener; checks the header that actually arrives."""

    received: list[tuple[str, str | None]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802 - http.server API
            self.rfile.read(int(self.headers.get("Content-Length", "0")))
            received.append((self.path, self.headers.get("Authorization")))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args: object) -> None:
            return

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    settings = TargetSettings(ghosttrace_token=SecretStr("test-ingest-token-0123456789"),
                              otlp_endpoint=f"http://127.0.0.1:{server.server_port}/api/v1/otlp")
    telemetry.shutdown_all()
    try:
        provider = telemetry.setup_tracing("otlp-config-test", otlp_endpoint=settings.otlp_endpoint,
                                           headers=settings.otlp_headers())
        with provider.get_tracer("t").start_as_current_span("probe"):
            pass
        assert provider.force_flush(10_000)
    finally:
        telemetry.shutdown_all()
        server.shutdown()
    assert received == [("/api/v1/otlp/v1/traces", "Bearer test-ingest-token-0123456789")]


def test_instance_id_comes_from_the_probe_when_it_owns_identities(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """With the lab-host probe as identity authority the span resource names the probe's instance."""
    import json
    from datetime import UTC, datetime, timedelta

    import pytest

    from ghosttrace._vendor.layertrace.workloads.demo_agent import events

    cid = "a1" * 32
    started = datetime.now(UTC)
    document = {"observed_at": (started - timedelta(seconds=5)).isoformat(),
                "services": {"order-api": {"container_id": cid, "instance_id": f"{cid}@old", "state": "running"}}}
    path = tmp_path / "services.json"
    path.write_text(json.dumps(document))
    monkeypatch.setenv("SUPPORT_IDENTITY_FROM_PROBE", "1")
    monkeypatch.setenv("SUPPORT_IDENTITY_TIMEOUT_SECONDS", "0")
    monkeypatch.setenv("LAYERTRACE_IDENTITY_FILE", str(path))
    monkeypatch.setenv("LAYERTRACE_SERVICE", "order-api")
    monkeypatch.delenv("SUPPORT_SERVICE_INSTANCE_ID", raising=False)
    monkeypatch.setattr(events, "local_container_id", lambda: cid[:12])
    monkeypatch.setattr(events, "_process_started_at", started)

    # An identity observed before this process started belongs to a previous generation: refuse it.
    with pytest.raises(RuntimeError, match="process start"):
        telemetry.service_instance_id("order-api")

    document["observed_at"] = (started + timedelta(seconds=1)).isoformat()
    document["services"]["order-api"]["instance_id"] = f"{cid}@2026-11-08T08:00:00.123456789Z"
    path.write_text(json.dumps(document))
    assert telemetry.service_instance_id("order-api") == f"{cid}@2026-11-08T08:00:00.123456789Z"

    monkeypatch.delenv("SUPPORT_IDENTITY_FROM_PROBE")  # telemetry-owned identity (no probe): service@container
    monkeypatch.setattr(telemetry, "local_container_id", lambda: cid)
    assert telemetry.service_instance_id("order-api") == f"order-api@{cid[:12]}"
