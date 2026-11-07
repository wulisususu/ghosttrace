# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Worker job handlers registry (diagnosis, RCA, patch generation, orchestration)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from ghosttrace.db.models import Job

Handler = Callable[[AsyncSession, Job], Awaitable[dict[str, Any]]]
HANDLERS: dict[str, Handler] = {}


class PermanentJobError(RuntimeError):
    """Do not retry (bad input, policy refusal, missing prerequisite)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def handler(kind: str) -> Callable[[Handler], Handler]:
    def register(fn: Handler) -> Handler:
        HANDLERS[kind] = fn
        return fn

    return register
