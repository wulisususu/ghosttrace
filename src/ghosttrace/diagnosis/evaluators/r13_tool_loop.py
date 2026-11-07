# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""R13: an agent repeats the same tool call within one task (loop)."""

from __future__ import annotations

from typing import Any

from ghosttrace.diagnosis.evaluators.base import (
    GhostTraceEvaluator,
    at_symptom,
    not_applicable,
    trace_of,
)

RULE_ID = "R13"
EVALUATOR_VERSION = "1.0.0"


def evaluate_r13(ctx: dict[str, Any]) -> dict[str, Any]:
    loops = at_symptom(ctx, "agent.tool_loop")
    if not loops:
        return not_applicable("repeated identical tool calls detected in one task")
    traces = {trace_of(e) for e in loops} - {None}
    calls = [e for e in ctx.get("events", []) if e.get("type") == "span.ended" and trace_of(e) in traces
             and (e.get("payload") or {}).get("tool_name")]
    biggest = max(int((e.get("payload") or {}).get("repeat_count", 0)) for e in loops)
    return {
        "applicable": True, "support_level": "high" if biggest >= 5 and calls else "medium",
        "supporting": [e["id"] for e in loops] + [e["id"] for e in calls[:20]], "contradicting": [],
        "missing": [] if calls else ["the individual tool-call spans of the looping task"],
        "detail": {"repeat_count": biggest, "tools": sorted({str(e["payload"].get("tool_name")) for e in loops}),
                   "aegis_profile": loops[0]["payload"].get("aegis_profile"),
                   "reasons": [f"same tool called {biggest} times in one task"]},
    }


class Evaluator(GhostTraceEvaluator):
    rule_id = RULE_ID
    version = EVALUATOR_VERSION
    title = "Agent tool-call loop"
    rule_file = "R13-tool-loop.yaml"
    fn = staticmethod(evaluate_r13)


def build() -> Evaluator:
    return Evaluator()
