# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""GhostTrace incident workflow (PRD FR-03) on top of LayerTrace's lifecycle.

LayerTrace keeps ``state`` (open/acknowledged/resolved, managed by its alerting
and recovery gate). GhostTrace adds ``workflow_status``:

detected → investigating → reproduced → patch_proposed → verifying → verified
→ awaiting_approval → resolved, with exits to blocked / failed / cancelled /
insufficient_evidence. Transitions are validated, compare-and-set on
``row_version``, recorded in ``incident_transitions`` and the audit chain.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from ghosttrace.audit import chain
from ghosttrace.db.models import Incident, IncidentTransition

TERMINAL_EXITS = {"blocked", "failed", "cancelled", "insufficient_evidence"}
ALLOWED: dict[str, set[str]] = {
    "detected": {"investigating", "insufficient_evidence", "cancelled", "resolved"},
    "investigating": {"reproduced", "insufficient_evidence", "blocked", "failed", "cancelled", "investigating", "resolved"},
    "reproduced": {"patch_proposed", "blocked", "failed", "cancelled", "investigating"},
    "patch_proposed": {"verifying", "patch_proposed", "blocked", "failed", "cancelled"},
    "verifying": {"verified", "patch_proposed", "blocked", "failed", "cancelled"},
    "verified": {"awaiting_approval", "patch_proposed", "cancelled"},
    "awaiting_approval": {"resolved", "patch_proposed", "blocked", "cancelled"},
    "resolved": {"investigating"},  # same fingerprint fired again → reopen investigation
    "blocked": {"investigating", "cancelled"},
    "failed": {"investigating", "cancelled"},
    "insufficient_evidence": {"investigating", "cancelled"},
    "cancelled": set(),
}


# Reconciliation of historical records only (spec incident-workflow-reconciliation): an incident the recovery gate
# already resolved, with a repair that stopped half way, may be closed by ``ghosttrace:reconcile`` — never by the
# manual API, never by any other actor, and ``resolved`` still needs the gate (``check_resolution``).
RECONCILE_ACTOR = "ghosttrace:reconcile"
RECONCILE_FROM = {"reproduced", "patch_proposed", "verifying", "verified", "awaiting_approval"}
RECONCILE_EDGES: dict[str, set[str]] = {status: {"resolved", "cancelled"} for status in RECONCILE_FROM}

# Security disposition (spec historical-alert-reconciliation): only the security review reaches ``contained``, and only
# a new block of the same fingerprint leaves it (back to investigating). Not in ``ALLOWED``: no manual or other path.
SECURITY_CATEGORY = "security.blocked_tool"
CONTAIN_FROM = {"detected", "investigating", "insufficient_evidence"}
REOPEN_ACTOR = "ghosttrace:detector"


class TransitionError(ValueError):
    pass


class ConcurrentModification(RuntimeError):
    pass


def check(current: str, target: str) -> None:
    if target not in ALLOWED.get(current, set()):
        raise TransitionError(f"incident workflow does not allow {current} -> {target}")


def check_security(incident: Incident, target: str, *, actor_id: str, security_review: bool) -> None:
    """``contained`` is entered only by the security review of a security incident, and left only when the detector
    sees the same fingerprint blocked again (``contained → investigating``)."""

    if target == "contained":
        if not security_review:
            raise TransitionError("only the security review can contain an incident")
        if incident.category != SECURITY_CATEGORY:
            raise TransitionError(f"only {SECURITY_CATEGORY} incidents can be contained (this one is {incident.category})")
        if incident.workflow_status not in CONTAIN_FROM:
            raise TransitionError(f"incident workflow does not allow {incident.workflow_status} -> contained")
        return
    if target != "investigating" or actor_id != REOPEN_ACTOR:
        raise TransitionError(f"a contained incident leaves only to investigating, by {REOPEN_ACTOR} (new block)")


def check_resolution(incident: Incident, target: str) -> None:
    """The workflow reaches ``resolved`` only after LayerTrace's recovery gate resolved the incident (all alerts
    resolved by business success, stable window, fresh sources). No actor, manual or automated, can skip it."""

    if target == "resolved" and incident.state != "resolved":
        raise TransitionError(f"incident workflow can be resolved only after the recovery gate passed "
                              f"(incident state is {incident.state!r})")


async def transition(
    session: AsyncSession,
    incident: Incident,
    target: str,
    *,
    actor_id: str,
    reason: str,
    basis: Mapping[str, Any] | None = None,
    expected_version: int | None = None,
    reconcile: bool = False,
    security_review: bool = False,
) -> Incident:
    if reconcile:
        if actor_id != RECONCILE_ACTOR:
            raise TransitionError(f"reconciliation transitions are made by {RECONCILE_ACTOR} only")
        if target not in RECONCILE_EDGES.get(incident.workflow_status, set()):
            raise TransitionError(f"reconciliation does not allow {incident.workflow_status} -> {target}")
    elif target == "contained" or incident.workflow_status == "contained":
        check_security(incident, target, actor_id=actor_id, security_review=security_review)
    else:
        check(incident.workflow_status, target)
    check_resolution(incident, target)
    version = incident.row_version if expected_version is None else expected_version
    result = await session.execute(
        update(Incident)
        .where(Incident.id == incident.id, Incident.row_version == version)
        .values(workflow_status=target, row_version=version + 1, updated_at=datetime.now(UTC))
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:  # type: ignore[attr-defined]
        raise ConcurrentModification(f"incident {incident.id} changed concurrently")
    previous = incident.workflow_status
    session.add(IncidentTransition(
        incident_id=incident.id, from_status=previous, to_status=target, actor_id=actor_id,
        reason=reason[:2000], basis=dict(basis or {}),
    ))
    await chain.append(session, actor_id=actor_id, action="incident.transition", entity_type="incident",
                       entity_id=incident.id, decision=target,
                       details={"from": previous, "to": target, "reason": reason[:500], "basis": dict(basis or {})})
    await session.flush()
    await session.refresh(incident)
    return incident


async def record_creation(session: AsyncSession, incident_id: uuid.UUID, *, basis: Mapping[str, Any]) -> None:
    session.add(IncidentTransition(incident_id=incident_id, from_status="none", to_status="detected",
                                   actor_id="ghosttrace:detector", reason="incident detected from telemetry",
                                   basis=dict(basis)))
    await chain.append(session, actor_id="ghosttrace:detector", action="incident.detected",
                       entity_type="incident", entity_id=incident_id, decision="detected", details=dict(basis))
