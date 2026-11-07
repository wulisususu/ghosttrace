# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Tool-call decision and untrusted-text scan endpoints (for generic_otel targets)."""

from __future__ import annotations

import asyncio
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from ghosttrace.api.auth import Principal, require_ingest, require_role
from ghosttrace.db.models import SecurityEvent
from ghosttrace.db.session import get_session
from ghosttrace.domain.ports import ToolActionRequest
from ghosttrace.security.aegis import degrade_decision
from ghosttrace.security.factory import security_provider

router = APIRouter(prefix="/api/v1/security", tags=["security"])


class DecideIn(BaseModel):
    tool_name: str = Field(min_length=1, max_length=256)
    arguments: dict[str, Any] = Field(default_factory=dict)
    session_id: str = Field(min_length=1, max_length=256)
    actor_id: str = Field(min_length=1, max_length=256)
    task_id: str | None = None
    trace_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    untrusted_context: list[str] = Field(default_factory=list, max_length=6)


class DecisionOut(BaseModel):
    decision: str
    reason: str
    source: str
    provider_status: str
    rule_id: str | None
    rule_ids: list[str]
    risk_score: int | None
    action_digest: str


class ScanIn(BaseModel):
    text: str = Field(min_length=1, max_length=20_000)


@router.post("/decide", response_model=DecisionOut)
async def decide(
    body: DecideIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_ingest())],
) -> DecisionOut:
    provider = security_provider()
    request = ToolActionRequest(tool_name=body.tool_name, arguments=body.arguments, session_id=body.session_id,
                                actor_id=body.actor_id, task_id=body.task_id, trace_id=body.trace_id,
                                untrusted_context=tuple(body.untrusted_context))
    try:
        decision = await asyncio.to_thread(provider.evaluate_tool_call, request)
        if decision.decision == "error":
            raise RuntimeError(decision.reason)
    except Exception as exc:
        decision = degrade_decision(provider.policy.get(body.tool_name), request, type(exc).__name__)  # type: ignore[attr-defined]
    session.add(SecurityEvent(
        project_id=principal.project_id, source=decision.source, provider_status=decision.provider_status,
        rule_id=decision.rule_id, rule_ids=list(decision.rule_ids), tool_name=body.tool_name,
        action_digest=decision.action_digest, behavior_fingerprint=decision.behavior_fingerprint,
        decision=decision.decision, executed=False, risk_score=decision.risk_score, reason=decision.reason,
        trace_id=body.trace_id, task_id=body.task_id, session_id=body.session_id[:256], actor_id=body.actor_id,
    ))
    return DecisionOut(decision=decision.decision, reason=decision.reason, source=decision.source,
                       provider_status=decision.provider_status, rule_id=decision.rule_id,
                       rule_ids=list(decision.rule_ids), risk_score=decision.risk_score,
                       action_digest=decision.action_digest)


@router.post("/scan")
async def scan(body: ScanIn, principal: Annotated[Principal, Depends(require_role("operator"))]) -> dict[str, Any]:
    return dict(await asyncio.to_thread(security_provider().scan_untrusted_text, body.text))
