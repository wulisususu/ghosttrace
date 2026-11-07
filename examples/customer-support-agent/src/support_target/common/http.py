# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""ASGI tracing middleware: one SERVER span per request, W3C context extraction,
exception recording with stack trace, ``x-trace-id`` response header."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from opentelemetry import trace
from opentelemetry.trace import SpanKind, Status, StatusCode

from support_target.common.telemetry import extract_context, record_exception, tracer

Scope = dict[str, Any]
Receive = Callable[[], Awaitable[dict[str, Any]]]
Send = Callable[[dict[str, Any]], Awaitable[None]]


class TracingMiddleware:
    def __init__(self, app: Any, *, service: str) -> None:
        self.app = app
        self.service = service

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = {k.decode("latin-1"): v.decode("latin-1") for k, v in scope.get("headers", [])}
        ctx = extract_context(headers)
        route = scope.get("path", "")
        status_holder: dict[str, int] = {}
        span_tracer = tracer(self.service)
        with span_tracer.start_as_current_span(
            f"{scope.get('method', 'GET')} {route}",
            context=ctx,
            kind=SpanKind.SERVER,
            attributes={
                "http.request.method": scope.get("method", ""),
                "url.path": route,
                "server.service": self.service,
            },
            record_exception=False,  # recorded explicitly (with stack) below; avoids duplicates
            set_status_on_exception=False,
        ) as span:
            trace_id = format(span.get_span_context().trace_id, "032x")

            async def send_wrapper(message: dict[str, Any]) -> None:
                if message["type"] == "http.response.start":
                    status_holder["status"] = int(message["status"])
                    message.setdefault("headers", [])
                    message["headers"] = list(message["headers"]) + [
                        (b"x-trace-id", trace_id.encode())
                    ]
                await send(message)

            try:
                await self.app(scope, receive, send_wrapper)
            except Exception as exc:
                record_exception(span, exc)
                span.set_attribute("http.response.status_code", 500)
                raise
            status = status_holder.get("status", 500)
            span.set_attribute("http.response.status_code", status)
            if status >= 500:
                span.set_status(Status(StatusCode.ERROR, f"HTTP {status}"))


def current_trace_id() -> str | None:
    ctx = trace.get_current_span().get_span_context()
    return format(ctx.trace_id, "032x") if ctx.is_valid else None
