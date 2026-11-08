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
