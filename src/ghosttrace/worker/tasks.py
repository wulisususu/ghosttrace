# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Built-in worker job handlers."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from ghosttrace.db.models import Incident, Job
from ghosttrace.worker.handlers import PermanentJobError, handler


@handler("diagnosis.run")
async def run_diagnosis(session: AsyncSession, job: Job) -> dict[str, Any]:
    from ghosttrace.rca.service import diagnose_with_optional_llm

    incident = await session.get(Incident, uuid.UUID(job.payload["incident_id"]))
    if incident is None:
        raise PermanentJobError("not_found", "incident not found")
    if incident.workflow_status in ("cancelled",):
        raise PermanentJobError("incident_closed", f"incident is {incident.workflow_status}")
    diagnosis, created = await diagnose_with_optional_llm(
        session, incident, actor_id=job.owner_id, job_id=job.id, use_llm=bool(job.payload.get("use_llm", True)),
        force=bool(job.payload.get("force", False)),
    )
    return {"diagnosis_id": str(diagnosis.id), "revision": diagnosis.revision, "created": created,
            "assessment": diagnosis.assessment, "generated_by": diagnosis.generated_by}


@handler("patch.generate")
async def run_patch_generation(session: AsyncSession, job: Job) -> dict[str, Any]:
    from ghosttrace.db.models import Diagnosis
    from ghosttrace.repair.generator import PatchRefused, generate_patch

    diagnosis = await session.get(Diagnosis, uuid.UUID(job.payload["diagnosis_id"]))
    if diagnosis is None:
        raise PermanentJobError("not_found", "diagnosis not found")
    try:
        patch = await generate_patch(session, diagnosis, actor_id=job.owner_id, job_id=job.id)
    except PatchRefused as exc:
        raise PermanentJobError(exc.code, str(exc)) from exc
    return {"patch_id": str(patch.id), "status": patch.status, "version": patch.version,
            "violations": patch.risk.get("violations", [])}


@handler("lab.apply.advance")
async def run_lab_apply_step(session: AsyncSession, job: Job) -> dict[str, Any]:
    """Outbox consumer of the apply-to-lab saga (ADR-0013)."""

    from ghosttrace.approval.lab_apply import LabApplyError, run_step_job

    try:
        return await run_step_job(session, job)
    except LabApplyError as exc:
        raise PermanentJobError(exc.code, str(exc)) from exc


@handler("lab.experiment.advance")
async def run_lab_experiment_step(session: AsyncSession, job: Job) -> dict[str, Any]:
    """Outbox consumer of the Fault Lab inject/restore saga (ADR-0016)."""

    from ghosttrace.lab.experiments import LabError, run_step_job

    try:
        return await run_step_job(session, job)
    except LabError as exc:
        raise PermanentJobError(exc.code, str(exc)) from exc
