# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Periodic sweeps (cadence adapted from LayerTrace's worker job table; see worker/main.py)."""

from __future__ import annotations

import logging
import time

from ghosttrace.db.session import session_scope

logger = logging.getLogger(__name__)
_last_retention: float | None = None


async def run_retention_if_due(*, force: bool = False) -> dict[str, int] | None:
    """LayerTrace's hourly ``retention_sweep`` job (interval: RETENTION_SWEEP_SECONDS)."""

    global _last_retention
    from ghosttrace.config import get_settings
    from ghosttrace.worker.retention import enforce_retention

    now = time.monotonic()
    if not force and _last_retention is not None and now - _last_retention < get_settings().retention_sweep_seconds:
        return None
    _last_retention = now
    async with session_scope() as session:
        result = await enforce_retention(session)
    if result.expired_evidence or result.deleted_events or result.deleted_diagnoses:
        logger.info("retention sweep %s", result.as_dict())
    return result.as_dict()


async def run_all() -> dict[str, int]:
    from ghosttrace.approval.lab_apply import reconcile as reconcile_lab_applies
    from ghosttrace.approval.service import expire_approvals
    from ghosttrace.incidents.detection import detect_incidents, sweep_incident_recovery
    from ghosttrace.ingestion.sources import sweep_staleness
    from ghosttrace.lab.experiments import enforce_deadlines
    from ghosttrace.lab.experiments import reconcile as reconcile_experiments
    from ghosttrace.projects import ensure_default_project
    from ghosttrace.runner.dispatch import mark_offline_runners, sweep_dead_runner_jobs

    out: dict[str, int] = {}
    async with session_scope() as session:
        out["stale_sources"] = len(await sweep_staleness(session))
        project = await ensure_default_project(session)
        out["incidents"] = len(await detect_incidents(session, project))
        out["recovered"] = len(await sweep_incident_recovery(session))
    for name, fn in (("lab_deadlines", enforce_deadlines), ("runners_offline", mark_offline_runners),
                     ("runner_jobs_dead_lettered", sweep_dead_runner_jobs),
                     ("approvals_expired", expire_approvals), ("lab_apply_steps_requeued", reconcile_lab_applies),
                     ("lab_experiment_steps_requeued", reconcile_experiments)):
        async with session_scope() as session:
            out[name] = int(await fn(session))
    retention = await run_retention_if_due()
    if retention is not None:
        out["retention_deleted_events"] = retention["deleted_events"]
    return out
