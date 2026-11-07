# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""R12: HTTP 503 from a dependency — transient vs persistent, never a code bug by itself."""

from __future__ import annotations

from typing import Any

from ghosttrace.diagnosis.evaluators.base import (
    GhostTraceEvaluator,
    at_symptom,
    causal,
    load_metadata,
    not_applicable,
)

RULE_ID = "R12"
EVALUATOR_VERSION = "1.0.0"


def evaluate_r12(ctx: dict[str, Any]) -> dict[str, Any]:
    unavailable = at_symptom(ctx, "http.unavailable")
    if not unavailable:
        return not_applicable("HTTP 503 without an unhandled exception on the symptom service")
    threshold = int(load_metadata("R12-service-unavailable.yaml")["thresholds"]["persistent_min_failures"])
    first = min(e.get("occurred_at", "") for e in unavailable)
    successes = [e for e in at_symptom(ctx, "span.ended")
                 if (e.get("payload") or {}).get("span_kind") == "server"
                 and isinstance((e.get("payload") or {}).get("http_status"), int)
                 and e["payload"]["http_status"] < 500 and e.get("occurred_at", "") > first]
    code_bugs = [e for e in at_symptom(ctx, "http.request.failed") if (e.get("payload") or {}).get("exception_type")]
    persistent = len(unavailable) >= threshold and not successes
    impact = causal(ctx, "tool.failed", "task.failed")
    support = "high" if persistent or (unavailable and impact and not successes) else "medium"
    if code_bugs:
        support = "low"
    missing = [] if impact else ["upstream tool/task failure caused by the 503"]
    if len(unavailable) < threshold and not successes:
        missing.append(f"at least {threshold} observations to classify the outage as persistent")
    return {
        "applicable": True, "support_level": support, "supporting": [e["id"] for e in unavailable + impact],
        "contradicting": [e["id"] for e in code_bugs], "missing": missing,
        "detail": {"classification": "persistent" if persistent else ("transient" if successes else "undetermined"),
                   "failures": len(unavailable), "successes_after_first_failure": len(successes),
                   "reasons": [f"{len(unavailable)} HTTP 503 response(s); {len(successes)} later success(es)"]},
    }


class Evaluator(GhostTraceEvaluator):
    rule_id = RULE_ID
    version = EVALUATOR_VERSION
    title = "Dependency unavailable (HTTP 503)"
    rule_file = "R12-service-unavailable.yaml"
    fn = staticmethod(evaluate_r12)


def build() -> Evaluator:
    return Evaluator()
