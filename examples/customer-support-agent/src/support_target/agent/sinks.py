# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Security decisions → GhostTrace (LayerTrace-format ``security.tool_decision`` events)."""

from __future__ import annotations

from ghosttrace.domain.ports import SecurityDecision, ToolActionRequest
from ghosttrace.sdk.events import TaskEventClient


class EventDecisionSink:
    def __init__(self, events: TaskEventClient) -> None:
        self.events = events
        self.recorded: list[dict[str, object]] = []

    def record(self, request: ToolActionRequest, decision: SecurityDecision, *, executed: bool) -> None:
        attributes = {
            "tool_name": request.tool_name,
            "decision": decision.decision,
            "executed": executed,
            "rule_id": decision.rule_id,
            "rule_ids": list(decision.rule_ids),
            "risk_score": decision.risk_score,
            "action_digest": decision.action_digest,
            "behavior_fingerprint": decision.behavior_fingerprint,
            "security_source": decision.source,
            "provider_status": decision.provider_status,
            "reason": decision.reason[:300],
            "session_ref": request.session_id[:64],
        }
        self.recorded.append(attributes)
        if request.task_id:
            self.events.emit(
                "security.tool_decision", request.task_id, attributes,
                trace_id=request.trace_id, span_id=request.span_id,
            )
            if decision.decision == "deny" and not executed:
                self.events.emit(
                    "security.tool_blocked", request.task_id,
                    {k: attributes[k] for k in ("tool_name", "rule_id", "rule_ids", "risk_score",
                                                 "action_digest", "security_source", "provider_status", "reason")},
                    trace_id=request.trace_id, span_id=request.span_id,
                )
