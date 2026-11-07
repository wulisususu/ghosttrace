# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""R11: the caller cannot connect to its dependency (connection refused)."""

from __future__ import annotations

from typing import Any

from ghosttrace.diagnosis.evaluators.base import (
    GhostTraceEvaluator,
    at_symptom,
    causal,
    not_applicable,
    trace_of,
)

RULE_ID = "R11"
EVALUATOR_VERSION = "1.0.0"


def evaluate_r11(ctx: dict[str, Any]) -> dict[str, Any]:
    refusals = at_symptom(ctx, "dependency.connection_refused")
    if not refusals:
        return not_applicable("connection refused observed by the symptom service")
    traces = {trace_of(e) for e in refusals} - {None}
    tool_failures = [e for e in at_symptom(ctx, "tool.failed")
                     if (e.get("payload") or {}).get("error_class") == "connection_refused"]
    task_failures = [e for e in causal(ctx, "task.failed", "tool.failed") if trace_of(e) in traces and e not in tool_failures]
    addresses = sorted({str(e["payload"].get("target_address")) for e in refusals if e["payload"].get("target_address")})
    successes = [e for e in at_symptom(ctx, "span.ended")
                 if (e.get("payload") or {}).get("tool_name") and (e.get("payload") or {}).get("status_code") != "error"
                 and e.get("occurred_at", "") > min(r.get("occurred_at", "") for r in refusals)]
    missing = [] if addresses else ["observed target address of the refused connection"]
    support = "high" if (len(refusals) >= 2 or task_failures) and not successes else ("medium" if not successes else "low")
    return {
        "applicable": True, "support_level": support,
        "supporting": [e["id"] for e in refusals + tool_failures + task_failures],
        "contradicting": [e["id"] for e in successes], "missing": missing,
        "detail": {"reasons": [f"{len(refusals)} connection refusal(s) to {', '.join(addresses) or 'unknown address'}"],
                   "target_addresses": addresses, "transient": bool(successes)},
    }


class Evaluator(GhostTraceEvaluator):
    rule_id = RULE_ID
    version = EVALUATOR_VERSION
    title = "Dependency connection refused"
    rule_file = "R11-connection-refused.yaml"
    fn = staticmethod(evaluate_r11)


def build() -> Evaluator:
    return Evaluator()
