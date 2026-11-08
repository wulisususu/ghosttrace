# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""OpenTelemetry wiring shared by the support target services.

* One ``TracerProvider`` per process with ``service.name``,
  ``service.instance.id`` and (when running in Docker) ``container.id``.
* With ``SUPPORT_IDENTITY_FROM_PROBE=1`` (lab host running the LayerTrace probe,
  GhostTrace ``GHOSTTRACE_IDENTITY_AUTHORITY=probe``) the instance ID is the one
  the probe observed for this exact container (full container ID + StartedAt),
  read through the vendored LayerTrace ``wait_for_identity``; the process does
  not start with an identity the probe cannot vouch for.
* OTLP/HTTP export to GhostTrace when ``SUPPORT_OTLP_ENDPOINT`` is set;
  tests can attach an in-memory exporter instead.
* W3C trace context is propagated explicitly through HTTP headers and MCP
  tool arguments, so a single user request keeps one ``trace_id``.
* Prompt text, model output and tool argument values are never set as span
  attributes (PRD §6.2 / FR-02).
"""

from __future__ import annotations

import os
import socket
import traceback
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from opentelemetry import context as otel_context
from opentelemetry import propagate, trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SimpleSpanProcessor, SpanExporter
from opentelemetry.trace import Span, Status, StatusCode

from ghosttrace._vendor.layertrace.workloads.demo_agent.events import wait_for_identity
from ghosttrace.sdk.identity import local_container_id

_PROVIDERS: dict[str, TracerProvider] = {}
_PROCESS_STARTED_AT = datetime.now(UTC)


def service_instance_id(service: str) -> str:
    explicit = os.environ.get("SUPPORT_SERVICE_INSTANCE_ID")
    if explicit:
        return explicit
    if os.environ.get("SUPPORT_IDENTITY_FROM_PROBE", "").lower() in {"1", "true", "yes"}:
        # LAYERTRACE_IDENTITY_FILE / LAYERTRACE_SERVICE select the probe document and this service.
        timeout = float(os.environ.get("SUPPORT_IDENTITY_TIMEOUT_SECONDS", "60"))
        return str(wait_for_identity(service, timeout=timeout, require_current=True)["instance_id"])
    container = local_container_id()
    host = container[:12] if container else socket.gethostname()
    return f"{service}@{host}"


def setup_tracing(
    service: str,
    *,
    otlp_endpoint: str = "",
    headers: Mapping[str, str] | None = None,
    exporter: SpanExporter | None = None,
) -> TracerProvider:
    """Create (once) the tracer provider for ``service``."""

    if service in _PROVIDERS and exporter is None:
        return _PROVIDERS[service]
    attributes: dict[str, Any] = {
        "service.name": service,
        "service.instance.id": service_instance_id(service),
        "process.start_time": _PROCESS_STARTED_AT.isoformat(),
        "deployment.environment": os.environ.get("SUPPORT_ENVIRONMENT", "lab"),
    }
    container = local_container_id()
    if container:
        attributes["container.id"] = container
    provider = TracerProvider(resource=Resource.create(attributes))
    if exporter is not None:
        provider.add_span_processor(SimpleSpanProcessor(exporter))
    elif otlp_endpoint:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        provider.add_span_processor(
            BatchSpanProcessor(
                OTLPSpanExporter(
                    endpoint=otlp_endpoint.rstrip("/") + "/v1/traces", headers=dict(headers or {})
                )
            )
        )
    _PROVIDERS[service] = provider
    return provider


def tracer(service: str) -> trace.Tracer:
    return setup_tracing(service).get_tracer(f"support_target.{service}")


def inject_headers(carrier: dict[str, str] | None = None) -> dict[str, str]:
    carrier = dict(carrier or {})
    propagate.inject(carrier)
    return carrier


def extract_context(carrier: Mapping[str, str]) -> otel_context.Context:
    return propagate.extract(dict(carrier))


def current_ids() -> tuple[str | None, str | None]:
    ctx = trace.get_current_span().get_span_context()
    if not ctx.is_valid:
        return None, None
    return format(ctx.trace_id, "032x"), format(ctx.span_id, "016x")


def record_exception(span: Span, exc: BaseException) -> None:
    """Record an exception with its stack (file paths + line numbers, no locals)."""

    span.record_exception(
        exc,
        attributes={
            "exception.stacktrace": "".join(
                traceback.format_exception(type(exc), exc, exc.__traceback__)
            )
        },
    )
    span.set_status(Status(StatusCode.ERROR, type(exc).__name__))


def shutdown_all() -> None:
    for provider in _PROVIDERS.values():
        provider.shutdown()
    _PROVIDERS.clear()
