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
from ghosttrace.runner.protocol import (
    FailureSignature,
    HttpRequestSpec,
    McpToolCallSpec,
    ReproductionManifest,
)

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


async def failing_tool_call(session: AsyncSession, incident: Incident) -> dict[str, Any]:
    """The first failed tool call of the incident's trace: tool name and error class (no arguments)."""

    if not incident.trace_id:
        return {}
    event = (await session.execute(
        select(Event).where(Event.trace_id == incident.trace_id, Event.type == "tool.failed")
        .order_by(Event.occurred_at).limit(1))).scalar_one_or_none()
    p = (event.payload or {}) if event is not None else {}
    if not p.get("tool_name"):
        return {}
    return {"tool": str(p["tool_name"]), "error_class": p.get("error_class")}


def replay_tool_arguments(scenario_id: str | None, tool: str) -> dict[str, Any] | None:
    """The tool arguments to replay, from the trusted fault catalogue only (spec ``mcp-config-repair``).

    Telemetry redacts tool arguments (L11), so only a scenario whose ``request.tool_call`` names the
    same tool supplies them; anything else returns ``None`` and the replay is refused.
    """

    scenario = load_scenarios().get(scenario_id or "") if scenario_id else None
    call = (scenario.request.get("tool_call") if scenario is not None else None) or {}
    if not isinstance(call, dict) or call.get("name") != tool or not isinstance(call.get("arguments", {}), dict):
        return None
    return dict(call.get("arguments") or {})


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
    top = (diagnosis.hypotheses or [{}])[0]
    loc = top.get("code_location") or {}
    identity = str((target.repair_scope or {}).get("repro_identity") or "demo-ada")
    fault_condition = {"type": "code_at_commit" if experiment is None or (experiment.scenario_id in ("GT-F001", "GT-F002"))
                       else "lab_experiment", "experiment_id": str(experiment.id) if experiment else None,
                       "scenario_id": experiment.scenario_id if experiment else None}
    if not request.get("path"):
        tool_call = await failing_tool_call(session, incident)
        if not tool_call:
            raise ManifestError("no failing HTTP request or tool call recorded for this incident; nothing to replay")
        return _tool_manifest(target, commit, lock, identity, tool_call, experiment, fault_condition, runs)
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
        fault_condition=fault_condition,
        environment={"SUPPORT_ENVIRONMENT": "lab"},
        runs=runs,
        expected_failure=FailureSignature(
            exception_type=request.get("exception_type"), http_status=request.get("http_status"),
            route=request.get("path"), top_frame_function=loc.get("function"), top_frame_file=loc.get("file"),
        ),
        steps=list(STEPS),
    )


def _tool_manifest(target: Target, commit: str, lock: str | None, identity: str, tool_call: dict[str, Any],
                   experiment: LabExperiment | None, fault_condition: dict[str, Any], runs: int) -> ReproductionManifest:
    """Replay of a failed MCP tool call (spec ``mcp-config-repair``, requirement 2)."""

    tool = tool_call["tool"]
    arguments = replay_tool_arguments(experiment.scenario_id if experiment else None, tool)
    if arguments is None:
        raise ManifestError(f"the failing tool call {tool} cannot be replayed: telemetry redacts tool arguments and no "
                            "trusted fault catalogue entry declares request.tool_call for it")
    arguments.setdefault("customer_key", identity)
    try:
        replay = McpToolCallSpec.model_validate({"tool": tool, "arguments": arguments, "identity_ref": f"seed:{identity}"})
    except ValueError as exc:
        raise ManifestError(f"failing tool call cannot be replayed: {exc}") from exc
    return ReproductionManifest(
        target_id=str(target.id), source_commit=commit, lock_digest=lock, mode="live_execution", input=replay,
        fault_condition=fault_condition, environment={"SUPPORT_ENVIRONMENT": "lab"}, runs=runs,
        expected_failure=FailureSignature(exception_type=tool_call.get("error_class"), route=replay.route),
        steps=[*STEPS[:2], "start the target service and its MCP server from the built image; the MCP server reads "
               "the checked-out deploy/lab.env", STEPS[3], "call the recorded tool through MCP `runs` times and "
               "collect the route and error class", STEPS[5]],
    )
