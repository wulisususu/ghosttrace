# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Idempotency-Key handling for critical writes (PRD §10)."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import Request
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from ghosttrace.api.errors import api_error
from ghosttrace.config import get_settings
from ghosttrace.db.models import IdempotencyRecord


def require_key(request: Request) -> str:
    key = request.headers.get("Idempotency-Key", "")
    if not 8 <= len(key) <= 200:
        raise api_error(400, "idempotency_key_required", "Idempotency-Key header (8-200 chars) is required")
    return key


def digest(body: Any) -> str:
    return hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()


async def replay(session: AsyncSession, *, key: str, actor_id: str, request: Request, body_digest: str) -> tuple[int, Any] | None:
    record = await session.get(IdempotencyRecord, (key, actor_id))
    if record is None:
        return None
    if record.expires_at <= datetime.now(UTC):
        await session.execute(delete(IdempotencyRecord).where(
            IdempotencyRecord.key == key, IdempotencyRecord.actor_id == actor_id))
        return None
    if record.method != request.method or record.path != request.url.path or record.request_digest != body_digest:
        raise api_error(409, "idempotency_key_reused", "Idempotency-Key was used for a different request")
    return record.response_status, record.response_body


async def remember(session: AsyncSession, *, key: str, actor_id: str, request: Request, body_digest: str,
                   status: int, response: Any) -> None:
    session.add(IdempotencyRecord(
        key=key, actor_id=actor_id, method=request.method, path=request.url.path,
        request_digest=body_digest, response_status=status, response_body=response,
        expires_at=datetime.now(UTC) + timedelta(seconds=get_settings().ghosttrace_idempotency_ttl_seconds),
    ))
    await session.flush()
