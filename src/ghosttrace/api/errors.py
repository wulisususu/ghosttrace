# SPDX-License-Identifier: Apache-2.0
# Provenance: upstream-adapted
# Upstream: LayerTrace@2c500731c4011d1a0d510856ae82956e54cec531:apps/control_plane/api/errors.py
# Changes: error body follows PRD §10 ({"error": {code, message, details}, "request_id"});
#   reuses the vendored ApiError class and ContractLimitError mapping (413).
"""Unified error responses."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from ghosttrace._vendor.layertrace.apps.control_plane.api.errors import ApiError
from ghosttrace._vendor.layertrace.packages.contracts.schemas import ContractLimitError
from ghosttrace.jobs.queue import IdempotencyConflict

logger = logging.getLogger(__name__)

__all__ = ["ApiError", "error_body", "register_exception_handlers"]


def error_body(request: Request, code: str, message: str, details: Any = None) -> dict[str, Any]:
    body: dict[str, Any] = {"error": {"code": code, "message": message},
                            "request_id": getattr(request.state, "request_id", None)}
    if details is not None:
        body["error"]["details"] = details
    return body


def _respond(request: Request, status: int, code: str, message: str, details: Any = None) -> JSONResponse:
    return JSONResponse(status_code=status, content=error_body(request, code, message, details),
                        headers={"Cache-Control": "no-store"})


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api_error(request: Request, exc: ApiError) -> JSONResponse:
        details = {"field": exc.field} if exc.field else getattr(exc, "details", None)
        return _respond(request, exc.status_code, exc.code, exc.message, details)

    @app.exception_handler(ContractLimitError)
    async def _limit(request: Request, exc: ContractLimitError) -> JSONResponse:
        return _respond(request, 413, "payload_too_large", exc.detail, {"limit_type": exc.limit_type})

    @app.exception_handler(IdempotencyConflict)
    async def _idempotency(request: Request, exc: IdempotencyConflict) -> JSONResponse:
        # The request-level replay record can expire while the job keeps its key for good; a reused
        # key for a different job is the client's conflict, never a server error (found 2026-11-22).
        return _respond(request, 409, "idempotency_key_reused", "Idempotency-Key was already used for a different job")

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = [
            {"loc": [str(p) for p in e.get("loc", [])], "msg": str(e.get("msg", "")), "type": e.get("type")}
            for e in exc.errors()
        ][:20]
        return _respond(request, 422, "validation_error", "request validation failed", errors)

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        detail = exc.detail
        if isinstance(detail, dict) and "code" in detail:
            return _respond(request, exc.status_code, str(detail["code"]), str(detail.get("message", "")),
                            detail.get("details"))
        codes = {401: "unauthorized", 403: "forbidden", 404: "not_found", 405: "method_not_allowed",
                 409: "conflict", 413: "payload_too_large", 429: "rate_limited"}
        return _respond(request, exc.status_code, codes.get(exc.status_code, "http_error"), str(detail))

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("unhandled error (request_id=%s)", getattr(request.state, "request_id", None))
        return _respond(request, 500, "internal_error", "internal server error")


def api_error(status: int, code: str, message: str, details: Any = None) -> ApiError:
    err = ApiError(status, code, message)
    err.details = details  # type: ignore[attr-defined]
    return err
