# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""FastAPI application factory."""

from __future__ import annotations

import time
import uuid
from collections import defaultdict, deque
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from ghosttrace import __version__
from ghosttrace.api.errors import error_body, register_exception_handlers
from ghosttrace.config import REPO_ROOT, get_settings

WEB_DIST = REPO_ROOT / "apps" / "web" / "dist"


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Request id, body-size limit, naive per-client rate limit, security headers."""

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
    app.add_middleware(RequestContextMiddleware)

    from ghosttrace.api.routers import health, telemetry

    app.include_router(health.router)
    app.include_router(telemetry.router)
    for name in ("session", "targets", "tasks", "incidents", "diagnoses", "reproductions", "patches",
                 "verifications", "approvals", "lab", "security", "security_api_extra", "audit", "jobs", "runners", "sources",
                 "search", "settings_api", "overview"):
        try:
            module = __import__(f"ghosttrace.api.routers.{name}", fromlist=["router"])
        except ModuleNotFoundError as exc:
            if exc.name == f"ghosttrace.api.routers.{name}":
                continue  # router not implemented yet in this milestone
            raise
        app.include_router(module.router)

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
