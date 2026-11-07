# SPDX-License-Identifier: Apache-2.0
# Provenance: upstream-dependency
# Uses: LayerTrace@2c50073 api/pagination.py (vendored encode_cursor/decode_cursor).
"""Shared API dependencies: pagination and project scope."""

from __future__ import annotations

from typing import Annotated

from fastapi import Query

from ghosttrace._vendor.layertrace.apps.control_plane.api.pagination import (
    decode_cursor,
    encode_cursor,
)
from ghosttrace.api.errors import ApiError, api_error
from ghosttrace.config import get_settings

__all__ = ["Limit", "decode_cursor_safe", "encode_cursor", "limit_param"]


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
