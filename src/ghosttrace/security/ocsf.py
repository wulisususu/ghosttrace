# SPDX-License-Identifier: Apache-2.0
# Provenance: upstream-dependency
# Uses: AI Aegis (ai-aegis==1.0.3, Goodevenin9/ai-aegis@f95d5b8) aegis.app.services.siem_ocsf
#   (encode_tool_audit_event, OCSF_VERSION) — the OCSF 1.3.0 encoder and its redaction tiers.
"""OCSF 1.3.0 export of tool-execution decisions (PRD FR-11, P1).

Each GhostTrace ``SecurityEvent`` (a decision taken at the tool execution
boundary) is mapped onto the payload of an AI Aegis tool-audit row and encoded
by Aegis as an OCSF class 1007 *Process Activity* event. As in Aegis,
``raw_data`` stays null: tool arguments, prompts and reasons never leave
GhostTrace; only the ``minimal`` and ``standard`` tiers are offered.

GhostTrace security events are not hash-chained themselves (the chain is the
audit log, verifiable at ``GET /api/v1/audit/integrity``), so the Aegis chain
witness fields carry their empty defaults; GhostTrace's own correlation fields
are added under ``unmapped.ghosttrace``.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any, Literal

from aegis.app.services.siem_ocsf import OCSF_VERSION, encode_tool_audit_event

from ghosttrace.db.models import SecurityEvent

Redaction = Literal["minimal", "standard"]

# GhostTrace decision → Aegis audit action vocabulary (allow / block / ...).
_ACTION = {"allow": "allow", "deny": "block", "ask": "confirm", "error": "error"}


def _risk(score: int | None) -> str:
    """Bucket a 0–100 risk score on Aegis' tool risk scale (read 20, write 50, delete 75, admin 90)."""
    if not score:
        return "info"
    if score >= 90:
        return "critical"
    if score >= 75:
        return "high"
    if score >= 50:
        return "medium"
    return "low"


def to_aegis_payload(row: SecurityEvent) -> dict[str, Any]:
    return {
        "action": _ACTION.get(row.decision, row.decision),
        "risk": _risk(row.risk_score),
        "function_name": row.tool_name,
        "tool_id": row.action_digest,
        "called_at": row.created_at.isoformat(),
        "actor_user": row.actor_id,
        "runtime_kind": row.source,
    }


def encode_security_events(rows: Iterable[SecurityEvent], *, redaction: Redaction = "standard") -> list[dict[str, Any]]:
    events = []
    for row in rows:
        event = encode_tool_audit_event(to_aegis_payload(row), redaction=redaction)
        correlation: dict[str, Any] = {
            "security_event_id": str(row.id),
            "decision": row.decision,
            "executed": row.executed,
            "provider_status": row.provider_status,
            "trace_id": row.trace_id,
            "task_id": row.task_id,
        }
        if redaction == "standard":
            correlation["rule_ids"] = list(row.rule_ids or ([row.rule_id] if row.rule_id else []))
        event["unmapped"]["ghosttrace"] = correlation
        events.append(event)
    return events


__all__ = ["OCSF_VERSION", "Redaction", "encode_security_events", "to_aegis_payload"]
