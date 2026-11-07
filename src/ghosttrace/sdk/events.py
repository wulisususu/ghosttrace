# SPDX-License-Identifier: Apache-2.0
# Provenance: upstream-dependency
# Uses: LayerTrace@2c50073 workloads/demo_agent/events.py + agents/vm_probe/spool.py (vendored):
#   ``build_task_event`` (LayerTrace event contract) and ``EventEmitter`` (durable SQLite
#   outbox, ACK-only deletion, background flush to ``/api/v1/events:batch``).
"""Durable task-event emission for diagnosed workloads.

GhostTrace exposes LayerTrace's ``POST /api/v1/events:batch`` contract, so the
vendored emitter is used unchanged; this module only points it at GhostTrace,
adds trace correlation and provides an explicit (non-env) configuration API.
"""

from __future__ import annotations

import os
import threading
from typing import Any

from ghosttrace._vendor.layertrace.workloads.demo_agent import events as _lt_events

# LayerTrace's builder marks only *.failed/timed_out/interrupted as errors; a blocked
# dangerous action is security-critical even though nothing "failed".
SEVERITY_OVERRIDES = {"security.tool_blocked": "critical", "tool.failed": "error"}


class TaskEventClient:
    """Emit LayerTrace-format task/tool events with GhostTrace trace correlation."""

    def __init__(
        self,
        *,
        api_base: str,
        token: str,
        state_dir: str,
        service: str,
        instance_id: str,
        observer: str | None = None,
    ) -> None:
        self.service = service
        self.instance_id = instance_id
        self.observer = observer or service
        self._enabled = bool(api_base)
        self._emitter: Any = None
        self._lock = threading.Lock()
        self._api_base = api_base.rstrip("/")
        self._token = token
        self._state_dir = state_dir

    @property
    def enabled(self) -> bool:
        return self._enabled

    def _get_emitter(self) -> Any:
        with self._lock:
            if self._emitter is None:
                # The vendored emitter reads its endpoint/token from module globals and its
                # state directory from the environment (LayerTrace deployment contract).
                _lt_events.API_BASE = self._api_base
                _lt_events.TOKEN = self._token
                previous = os.environ.get("WORKLOAD_STATE_DIR")
                os.environ["WORKLOAD_STATE_DIR"] = self._state_dir
                try:
                    self._emitter = _lt_events.EventEmitter()
                finally:
                    if previous is None:
                        os.environ.pop("WORKLOAD_STATE_DIR", None)
                    else:
                        os.environ["WORKLOAD_STATE_DIR"] = previous
            return self._emitter

    def build(
        self,
        event_type: str,
        task_id: str,
        attributes: dict[str, Any],
        *,
        trace_id: str | None = None,
        span_id: str | None = None,
    ) -> dict[str, Any]:
        event = _lt_events.build_task_event(
            event_type, task_id, attributes, service=self.service, instance_id=self.instance_id
        )
        event["source"] = self.observer
        if event_type in SEVERITY_OVERRIDES:
            event["severity"] = SEVERITY_OVERRIDES[event_type]
        if trace_id:
            event["correlation"]["trace_id"] = trace_id
        if span_id:
            # LayerTrace's Correlation contract only carries task_id/trace_id (extra=forbid);
            # the span id travels as a plain attribute.
            event["attributes"] = {**event["attributes"], "otel_span_id": span_id}
        return event

    def emit(
        self,
        event_type: str,
        task_id: str,
        attributes: dict[str, Any],
        *,
        trace_id: str | None = None,
        span_id: str | None = None,
    ) -> bool:
        if not self._enabled:
            return False
        payload = self.build(event_type, task_id, attributes, trace_id=trace_id, span_id=span_id)
        return bool(self._get_emitter().emit(payload))

    def flush(self) -> int:
        if not self._enabled or self._emitter is None:
            return 0
        return int(self._emitter.flush())

    def close(self) -> None:
        if self._emitter is not None:
            self._emitter.close()
            self._emitter = None
