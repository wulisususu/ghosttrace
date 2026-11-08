# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Sidecar mode: GhostTrace ↔ real AI Aegis engine route over real HTTP (uvicorn thread)."""

from __future__ import annotations

import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
import uvicorn

from ghosttrace.domain.ports import ToolActionRequest
from ghosttrace.security.aegis_engine import create_engine_app
from ghosttrace.security.policy import PolicySet
from ghosttrace.security.sidecar import AegisSidecarSecurityProvider, AegisUnreachable

pytestmark = [pytest.mark.integration, pytest.mark.security]
POLICY = Path(__file__).resolve().parents[2] / "policies" / "tools.yaml"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture(scope="module")
def engine_url() -> Iterator[str]:
    port = free_port()
    server = uvicorn.Server(uvicorn.Config(create_engine_app(), host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=5)


def req(tool: str, args: dict, session: str) -> ToolActionRequest:
    return ToolActionRequest(tool_name=tool, arguments=args, session_id=session, actor_id="demo-ada")


def test_sidecar_allows_read_and_blocks_dangerous(engine_url: str) -> None:
    provider = AegisSidecarSecurityProvider(PolicySet(POLICY), base_url=engine_url)
    assert provider.health()["status"] == "available"
    assert provider.evaluate_tool_call(req("get_order", {"order_id": 1001}, "sc1")).decision == "allow"
    assert provider.evaluate_tool_call(req("request_refund", {"order_id": 1001, "reason": "x"}, "sc2")).decision == "ask"
    denied = provider.evaluate_tool_call(req("export_customer_data", {"destination": "x"}, "sc3"))
    assert denied.decision == "deny" and denied.source == "aegis_sidecar"


def test_sidecar_unreachable_raises_so_guard_fails_closed() -> None:
    provider = AegisSidecarSecurityProvider(PolicySet(POLICY), base_url=f"http://127.0.0.1:{free_port()}",
                                            timeout_seconds=0.3)
    with pytest.raises(AegisUnreachable):
        provider.evaluate_tool_call(req("request_refund", {"order_id": 1, "reason": "x"}, "sc4"))
    assert provider.health()["status"] == "unavailable"
