# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""The vendored LayerTrace Docker socket proxy forwards only its read-only allowlist.

A recorder stands in for the Docker Engine on a real Unix socket; the proxy is
the vendored ``agents/vm_probe/socket_proxy.py`` served by a real HTTP server.
The test proves which requests reach "Docker" at all. Against a real daemon
this is RL-12 (NOT_RUN).
"""

from __future__ import annotations

import http.client
import os
import shutil
import socketserver
import tempfile
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from ghosttrace._vendor.layertrace.agents.vm_probe import socket_proxy

pytestmark = [pytest.mark.security]

CID = "c3" * 32


class _UnixHTTPServer(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True


@pytest.fixture()
def proxy(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[int, list[tuple[str, str]], Path]]:
    seen: list[tuple[str, str]] = []

    class FakeDocker(BaseHTTPRequestHandler):
        def _reply(self) -> None:
            seen.append((self.command, self.path))
            body = b'{"ok": true}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        do_GET = do_POST = do_DELETE = do_PUT = _reply

        def address_string(self) -> str:  # Unix sockets have no peer host
            return "docker"

        def log_message(self, *_args: object) -> None:
            return

    # AF_UNIX paths are limited to ~108 bytes, so use a short private directory.
    directory = Path(tempfile.mkdtemp(prefix="gt-sock-"))
    sock = directory / "docker.sock"
    docker = _UnixHTTPServer(str(sock), FakeDocker)
    threading.Thread(target=docker.serve_forever, daemon=True).start()
    monkeypatch.setenv("DOCKER_SOCKET", str(sock))
    server = ThreadingHTTPServer(("127.0.0.1", 0), socket_proxy.Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield server.server_port, seen, sock
    finally:
        server.shutdown()
        docker.shutdown()
        docker.server_close()
        shutil.rmtree(directory, ignore_errors=True)


def _call(port: int, method: str, path: str) -> int:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        connection.request(method, path, body=b"{}" if method != "GET" else None)
        response = connection.getresponse()
        response.read()
        return response.status
    finally:
        connection.close()


def test_only_read_only_docker_endpoints_reach_the_daemon(proxy) -> None:  # type: ignore[no-untyped-def]
    port, seen, _ = proxy
    allowed = ["/containers/json?all=1", f"/containers/{CID}/json", f"/containers/{CID}/stats?stream=false",
               "/events?since=1&until=2"]
    for path in allowed:
        assert _call(port, "GET", path) == 200, path

    refused = [
        ("GET", "/containers/abc/json"),            # short IDs are not identities
        ("GET", f"/containers/{CID}/archive"),      # file extraction
        ("GET", f"/containers/{CID}/logs"),         # application output may hold secrets
        ("GET", "/images/json"), ("GET", "/info"), ("GET", "/secrets"), ("GET", "/version"),
        ("POST", "/containers/create"), ("POST", f"/containers/{CID}/kill"), ("POST", f"/containers/{CID}/exec"),
        ("POST", f"/containers/{CID}/start"), ("DELETE", f"/containers/{CID}"), ("PUT", f"/containers/{CID}/archive"),
        ("PATCH", f"/containers/{CID}/update"),
    ]
    for method, path in refused:
        assert _call(port, method, path) == 403, (method, path)

    assert seen == [("GET", p) for p in allowed]


def test_unreachable_docker_socket_is_a_bounded_error(proxy) -> None:  # type: ignore[no-untyped-def]
    port, seen, sock = proxy
    os.unlink(sock)
    assert _call(port, "GET", "/containers/json") == 502
    assert seen == []
