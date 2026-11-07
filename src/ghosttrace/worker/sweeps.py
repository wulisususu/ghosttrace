# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Periodic sweeps (adapted cadence from LayerTrace's worker; see worker/main.py)."""

from __future__ import annotations

import logging

from ghosttrace.db.session import session_scope

logger = logging.getLogger(__name__)


async def run_all() -> dict[str, int]:
    from ghosttrace.incidents.detection import detect_incidents, sweep_incident_recovery
    from ghosttrace.ingestion.sources import sweep_staleness
    from ghosttrace.projects import ensure_default_project

    out: dict[str, int] = {}
    async with session_scope() as session:
        out["stale_sources"] = len(await sweep_staleness(session))
        project = await ensure_default_project(session)
        out["incidents"] = len(await detect_incidents(session, project))
        out["recovered"] = len(await sweep_incident_recovery(session))
    for name, fn_path in (("lab_deadlines", "ghosttrace.lab.experiments:enforce_deadlines"),
                          ("runners_offline", "ghosttrace.runner.dispatch:mark_offline_runners"),
                          ("approvals_expired", "ghosttrace.approval.service:expire_approvals")):
        module, _, attr = fn_path.partition(":")
        try:
            fn = getattr(__import__(module, fromlist=[attr]), attr)
        except (ModuleNotFoundError, AttributeError):
            continue
        async with session_scope() as session:
            out[name] = int(await fn(session))
    return out
