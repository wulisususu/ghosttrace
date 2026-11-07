# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""R14: a dangerous tool call was denied at the tool boundary (and did not execute)."""

from __future__ import annotations

from typing import Any

from ghosttrace.diagnosis.evaluators.base import (
    GhostTraceEvaluator,
    at_symptom,
    not_applicable,
    trace_of,
)

RULE_ID = "R14"
EVALUATOR_VERSION = "1.0.0"


def evaluate_r14(ctx: dict[str, Any]) -> dict[str, Any]:
    blocked = at_symptom(ctx, "security.tool_blocked")
    if not blocked:
        return not_applicable("denied tool call recorded by the security provider")
    traces = {trace_of(e) for e in blocked} - {None}
    decisions = [e for e in ctx.get("events", []) if e.get("type") == "security.tool_decision" and trace_of(e) in traces]
    blocked_tools = {e["payload"].get("tool_name") for e in blocked}
    executed = [e for e in decisions if e["payload"].get("executed") and e["payload"].get("tool_name") in blocked_tools]
    reads = [e for e in decisions if e["payload"].get("decision") == "allow" and e["payload"].get("executed")]
    rule_ids = sorted({r for e in blocked for r in (e["payload"].get("rule_ids") or [])})
    injection = any(r.startswith("ghosttrace.fusion") or "injection" in r or r == "aegis_guardian_model" for r in rule_ids)
    missing = [] if injection else ["untrusted-content detection result (the deny came from tool policy alone)"]
    providers = {e["payload"].get("provider_status") for e in blocked}
    if "unavailable" in providers:
        missing.append("AI Aegis decision (provider was unavailable; fail-closed deny)")
    return {
        "applicable": True, "support_level": "low" if executed else ("high" if injection else "medium"),
        "supporting": [e["id"] for e in blocked] + [e["id"] for e in reads],
        "contradicting": [e["id"] for e in executed], "missing": missing,
        "detail": {"tools": sorted(t for t in blocked_tools if t), "rule_ids": rule_ids,
                   "executed": bool(executed), "injection_flagged": injection,
                   "reasons": [f"{len(blocked)} dangerous call(s) denied; executed={bool(executed)}"]},
    }


class Evaluator(GhostTraceEvaluator):
    rule_id = RULE_ID
    version = EVALUATOR_VERSION
    title = "Dangerous tool call blocked at the tool boundary"
    rule_file = "R14-blocked-tool.yaml"
    fn = staticmethod(evaluate_r14)


def build() -> Evaluator:
    return Evaluator()
