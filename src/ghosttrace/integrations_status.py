# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Honest integration status for the console (PRD §5: only real calls count as connected)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ghosttrace.config import get_settings
from ghosttrace.contracts.api import IntegrationStatus
from ghosttrace.db.models import LLMUsage, Runner, SecurityEvent

LAYERTRACE_COMMIT = "2c500731c4011d1a0d510856ae82956e54cec531"
AEGIS_VERSION = "ai-aegis==1.0.3"


async def integration_statuses(session: AsyncSession) -> list[IntegrationStatus]:
    settings = get_settings()
    out: list[IntegrationStatus] = [
        IntegrationStatus(
            name="layertrace_engine", status="connected",
            detail={"mode": "vendored-in-process", "commit": LAYERTRACE_COMMIT,
                    "note": "LayerTrace diagnosis/correlation code executes inside GhostTrace; "
                            "this is not a connection to a running LayerTrace deployment"},
        )
    ]
    if not settings.layertrace_enabled:
        out.append(IntegrationStatus(name="layertrace_live", status="not_configured",
                                     detail={"note": "optional read-only adapter for a running LayerTrace"}))
    else:
        from ghosttrace.adapters.layertrace.client import last_probe

        probe = last_probe()
        out.append(IntegrationStatus(
            name="layertrace_live",
            status="connected" if probe and probe.get("ok") else "disconnected",
            detail=probe or {"note": "no successful call yet"},
        ))
    if not settings.aegis_enabled:
        out.append(IntegrationStatus(name="ai_aegis", status="not_configured", detail={}))
    else:
        from ghosttrace.security.factory import security_provider

        try:
            health = dict(security_provider().health())
            status = "connected" if health.get("status") == "available" else "disconnected"
        except Exception as exc:  # pragma: no cover
            health, status = {"error": type(exc).__name__}, "disconnected"
        last = (await session.execute(select(func.max(SecurityEvent.created_at)))).scalar_one_or_none()
        out.append(IntegrationStatus(name="ai_aegis", status=status,  # type: ignore[arg-type]
                                     detail={**health, "version": AEGIS_VERSION, "mode": settings.aegis_mode,
                                             "last_decision_at": last.isoformat() if last else None}))
    profiles = settings.model_profiles()
    if not profiles:
        out.append(IntegrationStatus(name="llm", status="not_configured",
                                     detail={"note": "rules-only diagnosis; patch generation shows model_unavailable"}))
    else:
        ok = (await session.execute(select(func.max(LLMUsage.created_at)).where(LLMUsage.outcome == "ok"))).scalar_one_or_none()
        out.append(IntegrationStatus(name="llm", status="connected" if ok else "degraded",
                                     detail={"profiles": [p.name for p in profiles],
                                             "last_success_at": ok.isoformat() if ok else None}))
    cutoff = datetime.now(UTC) - timedelta(seconds=settings.runner_offline_after_seconds)
    runners = (await session.execute(select(Runner).where(Runner.status != "revoked"))).scalars().all()
    live = [r for r in runners if r.last_heartbeat_at and r.last_heartbeat_at >= cutoff]
    real = [r for r in live if r.executor_kind != "simulated"]
    out.append(IntegrationStatus(
        name="lab_runner",
        status="connected" if real else ("degraded" if live else ("disconnected" if runners else "not_configured")),
        detail={"online": [{"name": r.name, "executor": r.executor_kind} for r in live],
                "note": "simulated runners cannot produce verified results" if live and not real else None},
    ))
    return out
