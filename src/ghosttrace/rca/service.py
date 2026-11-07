# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Diagnosis entry point: rules first, optional LLM hypotheses fused after validation (M7)."""

from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from ghosttrace.db.models import Diagnosis, Incident
from ghosttrace.diagnosis.engine import RulesDiagnosisEngine


async def diagnose_with_optional_llm(
    session: AsyncSession, incident: Incident, *, actor_id: str, job_id: uuid.UUID | None = None,
    use_llm: bool = True, force: bool = False,
) -> tuple[Diagnosis, bool]:
    diagnosis, created = await RulesDiagnosisEngine().diagnose(session, incident, actor_id=actor_id, force=force)
    return diagnosis, created
