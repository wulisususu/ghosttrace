# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Derive GhostTrace event columns when vendored LayerTrace code inserts ``Event`` rows.

The vendored ingestion repository only knows LayerTrace columns; this hook
fills trace/span ids, service name, payload digest and removed keys so
GhostTrace queries (trace view, evidence) work on the same rows.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from sqlalchemy import event

from ghosttrace.db.models import Event


@event.listens_for(Event, "before_insert")
def _derive_event_columns(_mapper: Any, _connection: Any, target: Event) -> None:
    correlation = target.correlation or {}
    payload = target.payload or {}
    if not target.trace_id and correlation.get("trace_id"):
        target.trace_id = str(correlation["trace_id"]).lower()
    if not target.span_id and payload.get("otel_span_id"):
        target.span_id = str(payload["otel_span_id"])[:16]
    if not target.parent_span_id and payload.get("parent_span_id"):
        target.parent_span_id = str(payload["parent_span_id"])[:16]
    if not target.service:
        target.service = payload.get("service_name") or (target.source or None)
    if not target.payload_digest:
        canonical = json.dumps(payload, sort_keys=True, default=str)
        target.payload_digest = "sha256:" + hashlib.sha256(canonical.encode()).hexdigest()
    redacted = payload.get("_redacted") or {}
    if redacted and not target.removed_keys:
        target.removed_keys = list(redacted.get("removed_keys", []))
