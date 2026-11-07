# SPDX-License-Identifier: Apache-2.0
# Provenance: upstream-adapted
# Upstream: LayerTrace@2c500731c4011d1a0d510856ae82956e54cec531:workloads/demo_agent/tool_server.py
#   (active_fault(): expiring JSON fault file written by the lab executor; http_503 mode)
# Copyright (c) LayerTrace Project. Modifications Copyright (c) 2026 GhostTrace contributors.
# Changes: ASGI middleware for the Order API (GT-F003); fault file path from settings.
"""Expiring lab fault file → real service-layer HTTP 503 (GT-F003).

Only the lab executor writes the file (on a container labelled
``ghosttrace.lab=true``); the fault expires on its own and the health endpoint
reports it, mirroring LayerTrace's tool server.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

FAULT_PATH_ENV = "SUPPORT_LAB_FAULT_FILE"
DEFAULT_FAULT_PATH = "/var/lib/support-lab/fault.json"


def fault_path() -> Path:
    return Path(os.environ.get(FAULT_PATH_ENV, DEFAULT_FAULT_PATH))


def active_fault() -> dict[str, Any] | None:
    try:
        value = json.loads(fault_path().read_text())
    except (OSError, ValueError):
        return None
    if value.get("expires_at", 0) < time.time():
        return None
    return value if isinstance(value, dict) else None


class LabFaultMiddleware:
    """Returns 503 for business routes while an ``http_503`` lab fault is active."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] == "http" and scope.get("path") != "/health":
            fault = active_fault()
            if fault and fault.get("mode") == "http_503":
                body = json.dumps({"error": {"code": "service_unavailable", "message": "order service unavailable"},
                                   "lab_fault": True}).encode()
                await send({"type": "http.response.start", "status": 503,
                            "headers": [(b"content-type", b"application/json"), (b"retry-after", b"5")]})
                await send({"type": "http.response.body", "body": body})
                return
        await self.app(scope, receive, send)
