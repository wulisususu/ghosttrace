# SPDX-License-Identifier: Apache-2.0
# Provenance: upstream-dependency
# Uses: LayerTrace@2c50073 api/pagination.py (vendored encode_cursor/decode_cursor).
"""Shared API dependencies: pagination and project scope."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from ghosttrace._vendor.layertrace.apps.control_plane.api.pagination import (
    decode_cursor,
    encode_cursor,
)
from ghosttrace.api.errors import ApiError, api_error
from ghosttrace.config import get_settings
from ghosttrace.db.session import get_session

__all__ = ["Limit", "WriteSession", "decode_cursor_safe", "encode_cursor", "limit_param"]

# Critical writes (spec transaction-commit-before-response): a function-scoped session is committed when the
# route returns, BEFORE the response is sent. A failed commit becomes a 500 instead of a 2xx the client already
# received, and an immediate read or retry sees the write. ``get_session`` itself (and every other route) is
# unchanged: the default request scope commits after the response.
WriteSession = Annotated[AsyncSession, Depends(get_session, scope="function")]


def limit_param(limit: Annotated[int, Query(ge=1, le=1000)] = 50) -> int:
    return min(limit, get_settings().ghosttrace_max_page_size)


Limit = Annotated[int, Query(ge=1, le=1000)]


def decode_cursor_safe(cursor: str | None) -> tuple[str, str] | None:
    if not cursor:
        return None
    try:
        return decode_cursor(cursor)
    except ApiError as exc:
        raise api_error(400, "invalid_cursor", "cursor is invalid") from exc
