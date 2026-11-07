# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Telemetry intake: OTLP/HTTP traces and the LayerTrace event-batch contract."""

from __future__ import annotations

import gzip
import json
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from ghosttrace._vendor.layertrace.packages.contracts.schemas import ContractLimitError, EventBatch
from ghosttrace.api.auth import Principal, require_ingest
from ghosttrace.api.errors import api_error
from ghosttrace.db.session import get_session
from ghosttrace.ingestion.sources import record_source_error
from ghosttrace.projects import ensure_default_project
from ghosttrace.wiring import get_container

router = APIRouter(prefix="/api/v1", tags=["telemetry"])
MAX_DECOMPRESSED = 16 * 1024 * 1024


async def _body(request: Request) -> bytes:
    raw = await request.body()
    if request.headers.get("content-encoding", "").lower() == "gzip":
        decompressor = gzip.GzipFile(fileobj=__import__("io").BytesIO(raw))
        raw = decompressor.read(MAX_DECOMPRESSED + 1)
        if len(raw) > MAX_DECOMPRESSED:
            raise api_error(413, "payload_too_large", "decompressed body too large")
    return raw


@router.post("/otlp/v1/traces", summary="OTLP/HTTP trace export (protobuf or JSON)")
async def otlp_traces(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_ingest())],
) -> JSONResponse:
    content_type = request.headers.get("content-type", "application/x-protobuf")
    body = await _body(request)
    project = await ensure_default_project(session)
    try:
        outcome = await get_container().ingestion.ingest_otlp(session, project, body, content_type)
    except (ValueError, KeyError, json.JSONDecodeError, ValidationError) as exc:
        await record_source_error(session, source_type="otel", source_instance="otlp-http",
                                  code="parse_error", summary=type(exc).__name__)
        await session.commit()
        raise api_error(400, "invalid_otlp", "OTLP payload could not be parsed") from exc
    return JSONResponse(status_code=200, content={"partialSuccess": {}, "ghosttrace": outcome.as_ack()})


async def _native(request: Request, session: AsyncSession) -> dict[str, Any]:
    try:
        payload = json.loads(await _body(request))
        batch = EventBatch.model_validate(payload)
    except ContractLimitError:
        raise
    except (ValueError, ValidationError) as exc:
        await record_source_error(session, source_type="task_events", source_instance="events-batch",
                                  code="contract_violation", summary=str(exc)[:300])
        await session.commit()
        raise api_error(422, "contract_violation", "event batch violates the event contract") from exc
    project = await ensure_default_project(session)
    outcome = await get_container().ingestion.ingest_native(session, project, batch)
    return outcome.as_ack()


@router.post("/events:batch", status_code=202, summary="LayerTrace-compatible event batch")
async def events_batch(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_ingest())],
) -> dict[str, Any]:
    return await _native(request, session)


@router.post("/telemetry/events", status_code=202, summary="Native structured events (same contract)")
async def telemetry_events(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_ingest())],
) -> dict[str, Any]:
    return await _native(request, session)
