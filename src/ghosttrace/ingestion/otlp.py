# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""OTLP/HTTP trace payloads → LayerTrace event contract (ADR-0009).

Each span becomes a ``span.ended`` event; exception span-events become
``exception.recorded`` (with parsed stack frames); failing server spans become
``http.request.failed``; failing MCP tool spans become LayerTrace's
``tool.failed`` (consumed by upstream rule R3). Resource attributes identify
the service instance and container; parent/child spans across services yield
``depends_on`` edges observed from real traffic.

The internal attribute names are GhostTrace's normalized contract, not a claim
that they are official OpenTelemetry semantic conventions.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from google.protobuf.json_format import MessageToDict
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest

from ghosttrace._vendor.layertrace.packages.contracts.schemas import (
    Correlation,
    EventInput,
    ResourceRef,
)
from ghosttrace.ingestion.redact import redact_for_storage, scrub_text

INSTANCE_NAMESPACE = "otel.service_instance"
CONTAINER_NAMESPACE = "docker.container"
_FRAME = re.compile(r'File "(?P<file>[^"]+)", line (?P<line>\d+), in (?P<func>[^\n]+)')
MAX_FRAMES = 30
SPAN_KIND = {0: "unspecified", 1: "internal", 2: "server", 3: "client", 4: "producer", 5: "consumer"}


@dataclass
class ServiceIdentity:
    service: str
    instance_id: str
    container_id: str | None
    process_start: str | None
    attributes: dict[str, Any]


@dataclass
class SpanRecord:
    trace_id: str
    span_id: str
    parent_span_id: str | None
    name: str
    kind: str
    start: datetime
    end: datetime
    status_code: int
    status_message: str
    attributes: dict[str, Any]
    events: list[dict[str, Any]]
    identity: ServiceIdentity


@dataclass
class OTLPBatch:
    identities: dict[str, ServiceIdentity] = field(default_factory=dict)
    spans: list[SpanRecord] = field(default_factory=list)


def _any_value(value: dict[str, Any]) -> Any:
    if "stringValue" in value:
        return value["stringValue"]
    if "intValue" in value:
        return int(value["intValue"])
    if "doubleValue" in value:
        return float(value["doubleValue"])
    if "boolValue" in value:
        return bool(value["boolValue"])
    if "arrayValue" in value:
        return [_any_value(v) for v in value["arrayValue"].get("values", [])]
    if "kvlistValue" in value:
        return {kv["key"]: _any_value(kv.get("value", {})) for kv in value["kvlistValue"].get("values", [])}
    return None


def _attrs(items: list[dict[str, Any]] | None) -> dict[str, Any]:
    return {item["key"]: _any_value(item.get("value", {})) for item in items or []}


def _hex(value: str | None, size: int) -> str | None:
    """OTLP/JSON encodes ids as hex; protobuf→dict encodes bytes as base64."""

    if not value:
        return None
    if re.fullmatch(r"[0-9a-fA-F]+", value) and len(value) == size:
        return value.lower()
    import base64

    raw = base64.b64decode(value)
    return raw.hex() if raw else None


_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def _ts(nanos: Any) -> datetime:
    # Exact integer floor to microseconds, like datetime.now(). Going through a float
    # (nanos / 1e9) rounds to nearest and can land 1 µs after a native event taken at the same
    # clock tick, which on hosts with a coarse clock moved last_seen before first_seen.
    return _EPOCH + timedelta(microseconds=int(nanos) // 1000)


def parse_otlp(body: bytes, content_type: str) -> OTLPBatch:
    if "json" in content_type:
        document = json.loads(body.decode("utf-8"))
    else:
        message = ExportTraceServiceRequest()
        message.ParseFromString(body)
        document = MessageToDict(message)
    batch = OTLPBatch()
    for resource_spans in document.get("resourceSpans", []):
        rattrs = _attrs(resource_spans.get("resource", {}).get("attributes"))
        service = str(rattrs.get("service.name") or "unknown-service")
        instance = str(rattrs.get("service.instance.id") or f"{service}@unknown")
        identity = batch.identities.setdefault(
            instance,
            ServiceIdentity(
                service=service,
                instance_id=instance,
                container_id=str(rattrs["container.id"]) if rattrs.get("container.id") else None,
                process_start=str(rattrs.get("process.start_time")) if rattrs.get("process.start_time") else None,
                attributes={k: v for k, v in rattrs.items() if k.startswith(("deployment.", "service.", "telemetry.sdk."))},
            ),
        )
        for scope_spans in resource_spans.get("scopeSpans", []):
            for span in scope_spans.get("spans", []):
                kind_raw = span.get("kind", 0)
                kind = (
                    SPAN_KIND.get(kind_raw, "unspecified")
                    if isinstance(kind_raw, int)
                    else str(kind_raw).replace("SPAN_KIND_", "").lower()
                )
                status = span.get("status", {})
                code_raw = status.get("code", 0)
                code = code_raw if isinstance(code_raw, int) else {"STATUS_CODE_ERROR": 2, "STATUS_CODE_OK": 1}.get(code_raw, 0)
                batch.spans.append(
                    SpanRecord(
                        trace_id=_hex(span.get("traceId"), 32) or "",
                        span_id=_hex(span.get("spanId"), 16) or "",
                        parent_span_id=_hex(span.get("parentSpanId"), 16),
                        name=str(span.get("name", ""))[:200],
                        kind=kind,
                        start=_ts(span.get("startTimeUnixNano", 0)),
                        end=_ts(span.get("endTimeUnixNano", 0)),
                        status_code=code,
                        status_message=str(status.get("message", ""))[:200],
                        attributes=_attrs(span.get("attributes")),
                        events=[
                            {"name": ev.get("name"), "time": _ts(ev.get("timeUnixNano", 0)),
                             "attributes": _attrs(ev.get("attributes"))}
                            for ev in span.get("events", [])
                        ],
                        identity=identity,
                    )
                )
    return batch


def parse_frames(stacktrace: str) -> list[dict[str, Any]]:
    frames = [
        {"file": m["file"], "line": int(m["line"]), "function": m["func"].strip()[:120]}
        for m in _FRAME.finditer(stacktrace)
    ]
    return frames[-MAX_FRAMES:]


def _event(
    event_type: str,
    span: SpanRecord,
    attributes: dict[str, Any],
    *,
    occurred_at: datetime,
    observed_at: datetime,
    severity: str = "info",
    suffix: str = "",
) -> EventInput:
    cleaned, removed = redact_for_storage(attributes)
    if removed:
        cleaned["_redacted"] = {"removed_keys": removed}
    cleaned.update(
        {
            "otel_span_id": span.span_id,
            "parent_span_id": span.parent_span_id,
            "service_name": span.identity.service,
        }
    )
    task_id = span.attributes.get("ghosttrace.task_id")
    return EventInput(
        schema_version="1.0",
        event_id=f"otel:{span.trace_id}:{span.span_id}:{event_type}{suffix}",
        event_type=event_type,
        resource_ref=ResourceRef(namespace=INSTANCE_NAMESPACE, external_id=span.identity.instance_id),
        occurred_at=occurred_at,
        observed_at=observed_at,
        severity=severity,  # type: ignore[arg-type]
        source=f"otel:{span.identity.service}",
        provenance="observed",
        correlation=Correlation(trace_id=span.trace_id, task_id=str(task_id) if task_id else None),
        attributes=cleaned,
    )


def to_events(batch: OTLPBatch, *, received_at: datetime) -> list[EventInput]:
    events: list[EventInput] = []
    for span in batch.spans:
        if not span.trace_id or not span.span_id:
            continue
        a = span.attributes
        http_status = a.get("http.response.status_code")
        error_type = a.get("error.type")
        duration_ms = max(0, int((span.end - span.start).total_seconds() * 1000))
        base = {
            "span_name": span.name,
            "span_kind": span.kind,
            "duration_ms": duration_ms,
            "status_code": {0: "unset", 1: "ok", 2: "error"}.get(span.status_code, "unset"),
            "status_message": scrub_text(span.status_message) if span.status_message else None,
            "started_at": span.start.isoformat(),
            "http_method": a.get("http.request.method"),
            "url_path": a.get("url.path"),
            "http_status": http_status,
            "tool_name": a.get("gen_ai.tool.name"),
            "error_class": error_type,
            "agent_name": a.get("gen_ai.agent.name"),
        }
        events.append(
            _event("span.ended", span, {k: v for k, v in base.items() if v is not None},
                   occurred_at=span.end, observed_at=received_at,
                   severity="error" if span.status_code == 2 else "info")
        )
        for index, ev in enumerate(span.events):
            if ev["name"] != "exception":
                continue
            ea = ev["attributes"]
            stack = str(ea.get("exception.stacktrace", ""))
            frames = parse_frames(stack)
            stack_hash = hashlib.sha256(
                json.dumps([(f["file"], f["function"]) for f in frames]).encode()
            ).hexdigest()[:16]
            events.append(
                _event(
                    "exception.recorded", span,
                    {
                        "exception_type": ea.get("exception.type"),
                        "exception_message": scrub_text(str(ea.get("exception.message", "")))[:500],
                        "stack_frames": frames,
                        "stack_hash": stack_hash,
                        "span_name": span.name,
                        "url_path": a.get("url.path"),
                        "http_method": a.get("http.request.method"),
                        "tool_name": a.get("gen_ai.tool.name"),
                    },
                    occurred_at=ev["time"], observed_at=received_at, severity="error",
                    suffix=f".{index}",
                )
            )
        if (span.kind == "server" and a.get("http.request.method") and isinstance(http_status, int)
                and http_status >= 500):
            exc_types = [e["attributes"].get("exception.type") for e in span.events if e["name"] == "exception"]
            failure_type = "http.unavailable" if http_status == 503 and not exc_types else "http.request.failed"
            events.append(
                _event(
                    failure_type, span,
                    {"http_status": http_status, "http_method": a.get("http.request.method"),
                     "url_path": a.get("url.path"), "exception_type": exc_types[0] if exc_types else None,
                     "duration_ms": duration_ms},
                    occurred_at=span.end, observed_at=received_at, severity="error",
                )
            )
        if a.get("gen_ai.tool.name") and span.status_code == 2:
            error_class = str(error_type or "tool_error")
            payload: dict[str, Any] = {
                "tool_name": a.get("gen_ai.tool.name"),
                "error_class": error_class,
                "duration_ms": duration_ms,
            }
            if isinstance(http_status, int):
                payload["http_status"] = http_status
            if error_class == "timeout":
                payload["deadline_exceeded"] = True
            events.append(
                _event("tool.failed", span, payload, occurred_at=span.end, observed_at=received_at,
                       severity="error")
            )
            if error_class == "connection_refused":
                events.append(
                    _event("dependency.connection_refused", span,
                           {"tool_name": a.get("gen_ai.tool.name"), "error_class": error_class,
                            "target_address": a.get("server.address")},
                           occurred_at=span.end, observed_at=received_at, severity="error")
                )
    return events


def dependency_edges(batch: OTLPBatch) -> set[tuple[str, str]]:
    """(caller instance, callee instance) pairs from cross-service parent/child spans."""

    by_id = {(s.trace_id, s.span_id): s for s in batch.spans}
    edges: set[tuple[str, str]] = set()
    for span in batch.spans:
        if span.kind != "server" or not span.parent_span_id:
            continue
        parent = by_id.get((span.trace_id, span.parent_span_id))
        if parent and parent.identity.instance_id != span.identity.instance_id:
            edges.add((parent.identity.instance_id, span.identity.instance_id))
    return edges
