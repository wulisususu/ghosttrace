# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Settings / integrations: read-only configuration view + LayerTrace sync."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from ghosttrace import __version__
from ghosttrace.adapters.layertrace.client import LayerTraceClient
from ghosttrace.adapters.layertrace.importer import sync_snapshot
from ghosttrace.api.auth import Principal, require_role
from ghosttrace.api.errors import api_error
from ghosttrace.audit import chain
from ghosttrace.config import get_settings
from ghosttrace.db.session import get_session
from ghosttrace.projects import ensure_default_project

router = APIRouter(prefix="/api/v1", tags=["settings"])


@router.get("/settings")
async def read_settings(principal: Annotated[Principal, Depends(require_role("viewer"))]) -> dict[str, Any]:
    s = get_settings()
    return {
        "version": __version__,
        "environment": s.ghosttrace_env,
        "lab": {"enabled": s.lab_enabled, "max_ttl_seconds": s.lab_max_ttl_seconds,
                "code_fault_max_ttl_seconds": s.lab_code_fault_max_ttl_seconds, "scope": "lab only"},
        "model": {"provider": s.model_provider, "profiles": [
            {"name": p.name, "model": p.model, "base_url": p.base_url, "purposes": sorted(p.purposes),
             "api_key": "configured" if p.api_key else "not set"} for p in s.model_profiles()],
            "send_external": s.model_send_external, "job_token_budget": s.model_job_token_budget,
            "daily_cost_budget_usd": s.model_daily_cost_budget_usd},
        "security": {"aegis_enabled": s.aegis_enabled, "aegis_mode": s.aegis_mode, "fail_mode": "fail_closed"},
        "redaction": {"version": "v1", "stages": ["layertrace.redact_attributes", "aegis.mask_sensitive_value",
                                                   "ghosttrace.scrub_text"]},
        "layertrace": {"enabled": s.layertrace_enabled, "base_url": s.layertrace_base_url or None},
        "third_party": [
            {"name": "LayerTrace", "license": "Apache-2.0", "ref": "2c500731c4011d1a0d510856ae82956e54cec531",
             "use": "vendored diagnosis/correlation/ingestion modules"},
            {"name": "AI Aegis", "license": "Apache-2.0", "ref": "ai-aegis==1.0.3",
             "use": "tool-execution security, detectors, audit chain/approval patterns"},
        ],
    }


@router.post("/integrations/layertrace/sync")
async def layertrace_sync(
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_role("operator"))],
) -> dict[str, Any]:
    s = get_settings()
    if not s.layertrace_enabled or not s.layertrace_base_url:
        raise api_error(409, "layertrace_not_configured", "LAYERTRACE_ENABLED/LAYERTRACE_BASE_URL not set")
    try:
        client = LayerTraceClient(s.layertrace_base_url,
                                  s.layertrace_token.get_secret_value() if s.layertrace_token else "",
                                  timeout=s.layertrace_timeout_seconds)
    except ValueError as exc:
        raise api_error(409, "layertrace_misconfigured", str(exc)) from exc
    project = await ensure_default_project(session)
    result = await sync_snapshot(session, project, client, limit=s.layertrace_page_size)
    await chain.append(session, actor_id=principal.actor_id, action="layertrace.sync", entity_type="integration",
                       entity_id="layertrace", decision="ok" if result.get("ok") else "error", details=result)
    # get_session is request-scoped: its commit runs after the response is sent. Commit here so a
    # client reading /integrations right after the sync sees the source status it was told about.
    await session.commit()
    return result
