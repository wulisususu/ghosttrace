# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""ReproductionManifest construction from evidence (PRD FR-05)."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ghosttrace.db.models import Diagnosis, Event, Incident, LabExperiment, Target
from ghosttrace.lab.repository import GitError, LabRepo
from ghosttrace.reproduction.scenarios import load_scenarios
from ghosttrace.runner.protocol import FailureSignature, HttpRequestSpec, ReproductionManifest

STEPS = [
    "build image for source_commit from the authorized lab repository (trusted prepare phase, network allowed)",
    "start an ephemeral lab database seeded with support-lab-v1 (no production data)",
    "start the target service from the built image with a non-root user, read-only rootfs, no external network",
    "apply the fault condition (code faults are part of source_commit)",
    "replay the recorded request `runs` times and collect status, exception type and top frame",
    "tear down all containers, networks and volumes created for this job",
]


def digest(value: Any) -> str:
    return "sha256:" + hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


class ManifestError(ValueError):
    pass


async def failing_request(session: AsyncSession, incident: Incident) -> tuple[Event | None, dict[str, Any]]:
    """The first failing HTTP request of the incident's trace (method/path only; no bodies)."""

    if not incident.trace_id:
        return None, {}
    event = (await session.execute(
        select(Event).where(Event.trace_id == incident.trace_id,
                            Event.type.in_(("http.request.failed", "http.unavailable")))
        .order_by(Event.occurred_at).limit(1))).scalar_one_or_none()
    if event is None:
        return None, {}
    p = event.payload or {}
    return event, {"method": p.get("http_method") or "GET", "path": p.get("url_path"),
                   "http_status": p.get("http_status"), "exception_type": p.get("exception_type")}


def replay_body(scenario_id: str | None, method: str, path: str) -> dict[str, Any] | None:
    """The exact JSON body to replay, from the trusted fault catalogue (never from telemetry).

    Only a scenario that declares the same method and path *and* an explicit ``json_body``
    supplies one; anything else returns ``None`` and the POST is refused.
    """

    scenario = load_scenarios().get(scenario_id or "") if scenario_id else None
    if scenario is None:
        return None
    req = scenario.request
    if str(req.get("method", "")).upper() != method or req.get("path") != path:
        return None
    body = req.get("json_body")
    return dict(body) if isinstance(body, dict) else None


async def build_manifest(session: AsyncSession, incident: Incident, diagnosis: Diagnosis, target: Target,
                         *, runs: int = 3) -> ReproductionManifest:
    if not target.lab_repo_path:
        raise ManifestError("target has no authorized lab repository")
    repo = LabRepo(__import__("pathlib").Path(target.lab_repo_path))
    experiment = (await session.execute(
        select(LabExperiment).where(LabExperiment.target_id == target.id,
                                    LabExperiment.status.in_(("running", "restoring")))
        .order_by(LabExperiment.created_at.desc()).limit(1))).scalar_one_or_none()
    try:
        commit = str((experiment.inject_result or {}).get("faulty_commit") or "") if experiment else ""
        commit = commit or repo.head()
        lock = None
        for candidate in ("uv.lock", "pyproject.toml"):
            try:
                lock = digest(repo.show(commit, candidate))
                break
            except GitError:
                continue
    except GitError as exc:
        raise ManifestError(f"lab repository unavailable: {exc}") from exc
    event, request = await failing_request(session, incident)
    if not request.get("path"):
        raise ManifestError("no failing HTTP request recorded for this incident; nothing to replay")
    top = (diagnosis.hypotheses or [{}])[0]
    loc = top.get("code_location") or {}
    identity = str((target.repair_scope or {}).get("repro_identity") or "demo-ada")
    method = str(request["method"]).upper()
    body: dict[str, Any] | None = None
    if method == "POST":
        body = replay_body(experiment.scenario_id if experiment else None, method, str(request["path"]))
        if body is None:
            raise ManifestError("the failing request is a POST whose JSON body was not recorded (ingestion redacts "
                                "request bodies); it cannot be replayed faithfully. Declare request.json_body in the "
                                "fault scenario to make it replayable.")
    elif method != "GET":
        raise ManifestError(f"replay supports GET and POST only, not {method}")
    try:
        replay = HttpRequestSpec.model_validate({"method": method, "path": request["path"],
                                                 "identity_ref": f"seed:{identity}", "json_body": body})
    except ValueError as exc:
        raise ManifestError(f"failing request cannot be replayed: {exc}") from exc
    return ReproductionManifest(
        target_id=str(target.id), source_commit=commit, lock_digest=lock, mode="live_execution",
        input=replay,
        fault_condition={"type": "code_at_commit" if experiment is None or (experiment.scenario_id in ("GT-F001", "GT-F002"))
                         else "lab_experiment", "experiment_id": str(experiment.id) if experiment else None,
                         "scenario_id": experiment.scenario_id if experiment else None},
        environment={"SUPPORT_ENVIRONMENT": "lab"},
        runs=runs,
        expected_failure=FailureSignature(
            exception_type=request.get("exception_type"), http_status=request.get("http_status"),
            route=request.get("path"), top_frame_function=loc.get("function"), top_frame_file=loc.get("file"),
        ),
        steps=list(STEPS),
    )
