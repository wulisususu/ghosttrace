# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""FastAPI application factory."""

from __future__ import annotations

import time
import uuid
from collections import defaultdict, deque
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.base import BaseHTTPMiddleware

from ghosttrace import __version__
from ghosttrace.api.errors import error_body, register_exception_handlers
from ghosttrace.config import REPO_ROOT, get_settings

WEB_DIST = REPO_ROOT / "apps" / "web" / "dist"


class BodySizeLimitMiddleware:
    """Counts the request body bytes actually received; no reliance on Content-Length.

    A chunked request (or one that lies about its length) is cut off as soon as the running
    total passes ``GHOSTTRACE_MAX_BODY_BYTES``: the read raises a 413 ``HTTPException``, which
    FastAPI re-raises from body parsing and the app's handler turns into the standard error body.
    If nothing has been sent yet when it escapes, a 413 is written here.
    """

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        limit = get_settings().ghosttrace_max_body_bytes
        received = 0
        started = False

        async def limited_receive() -> dict[str, Any]:
            nonlocal received
            message: dict[str, Any] = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    raise HTTPException(413, {"code": "payload_too_large", "message": "request body too large",
                                                       "details": {"limit_bytes": limit}})
            return message

        async def tracking_send(message: dict[str, Any]) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracking_send)
        except StarletteHTTPException as exc:
            if exc.status_code != 413 or started:
                raise
            request_id = (scope.get("state") or {}).get("request_id")
            response = JSONResponse(status_code=413, headers={"Cache-Control": "no-store"}, content={
                "error": {"code": "payload_too_large", "message": "request body too large",
                          "details": {"limit_bytes": limit}}, "request_id": request_id})
            await response(scope, receive, send)


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Request id, early Content-Length rejection, naive per-client rate limit, security headers.

    The declared length is only a fast path; ``BodySizeLimitMiddleware`` enforces the limit on the
    bytes actually received.
    """

    def __init__(self, app: Any) -> None:
        super().__init__(app)
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    async def dispatch(self, request: Request, call_next):  # type: ignore[no-untyped-def]
        settings = get_settings()
        request.state.request_id = request.headers.get("X-Request-Id") or "req_" + uuid.uuid4().hex[:16]
        length = request.headers.get("content-length")
        if length and length.isdigit() and int(length) > settings.ghosttrace_max_body_bytes:
            return JSONResponse(status_code=413, content=error_body(request, "payload_too_large", "request body too large"))
        client = request.headers.get("authorization", "")[-12:] or (request.client.host if request.client else "local")
        now = time.monotonic()
        window = self._hits[client]
        while window and now - window[0] > 60:
            window.popleft()
        if len(window) >= settings.ghosttrace_rate_limit_per_minute:
            return JSONResponse(status_code=429, content=error_body(request, "rate_limited", "too many requests"))
        window.append(now)
        response = await call_next(request)
        response.headers["X-Request-Id"] = request.state.request_id
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        return response


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="GhostTrace API",
        version=__version__,
        description="Evidence-driven failure diagnosis, reproduction, and verified repair for AI Agents.",
        openapi_url="/openapi.json",
        docs_url="/docs",
        redoc_url=None,
    )
    register_exception_handlers(app)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[o for o in settings.ghosttrace_cors_origins.split(",") if o],
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "X-CSRF-Token", "X-Request-Id"],
    )
    app.add_middleware(BodySizeLimitMiddleware)  # inner: sees the request id set by RequestContextMiddleware
    app.add_middleware(RequestContextMiddleware)

    from ghosttrace.api.routers import health, telemetry

    app.include_router(health.router)
    app.include_router(telemetry.router)
    import importlib

    for name in ("session", "targets", "tasks", "incidents", "diagnoses", "reproductions", "patches",
                 "verifications", "approvals", "lab", "security", "security_api_extra", "audit", "jobs", "runners", "sources",
                 "settings_api", "overview", "probes", "identities", "reconciliation"):
        app.include_router(importlib.import_module(f"ghosttrace.api.routers.{name}").router)

    @app.get("/api/{rest:path}", include_in_schema=False)
    async def api_not_found(request: Request, rest: str) -> JSONResponse:
        return JSONResponse(status_code=404, content=error_body(request, "not_found", f"no API route /api/{rest}"))

    if WEB_DIST.exists():
        @app.get("/{path:path}", include_in_schema=False)
        async def spa(path: str) -> FileResponse:
            candidate = (WEB_DIST / path).resolve()
            if path and candidate.is_file() and WEB_DIST.resolve() in candidate.parents:
                return FileResponse(candidate)
            return FileResponse(WEB_DIST / "index.html")

    return app


def run() -> None:  # pragma: no cover - process entry
    import uvicorn

    uvicorn.run(create_app(), host="127.0.0.1", port=8080)


_ = Path  # keep import for type checkers
