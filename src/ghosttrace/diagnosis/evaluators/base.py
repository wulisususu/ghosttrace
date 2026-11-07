# SPDX-License-Identifier: Apache-2.0
# Provenance: upstream-dependency
# Uses: LayerTrace@2c50073 diagnosis/association.py (related_event, affected_instances) and
#   integrations/protocols.py (CandidateEvaluation, DiagnosticContext) – the evaluator contract.
"""Shared plumbing for GhostTrace evaluators (LayerTrace evaluator contract)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import yaml

from ghosttrace._vendor.layertrace.apps.control_plane.diagnosis.association import related_event
from ghosttrace._vendor.layertrace.apps.control_plane.integrations.protocols import (
    CandidateEvaluation,
    DiagnosticContext,
)

RULES_DIR = Path(__file__).resolve().parents[4] / "rules"
INFRA_CRASH_TYPES = ("container.exit", "container.oom", "container.cgroup_oom", "kernel.oom_kill")


def ctx_dict(context: DiagnosticContext | dict[str, Any]) -> dict[str, Any]:
    if isinstance(context, dict):
        return context
    return {
        "events": context.events, "tasks": context.tasks, "symptom_resource_id": context.symptom_resource_id,
        "topology_nodes": context.topology_nodes, "topology_edges": context.topology_edges,
        "symptom_time": context.symptom_time, "window": context.window, "baseline": context.baseline,
        "time_confidence": context.time_confidence,
    }


def at_symptom(ctx: dict[str, Any], *types: str) -> list[dict[str, Any]]:
    return [e for e in ctx.get("events", []) if e.get("type") in types
            and e.get("resource_id") == ctx.get("symptom_resource_id")]


def causal(ctx: dict[str, Any], *types: str) -> list[dict[str, Any]]:
    """Events of the given types on causally related instances (LayerTrace association)."""

    return [e for e in ctx.get("events", []) if e.get("type") in types and related_event(e, ctx)]


def trace_of(event: dict[str, Any]) -> str | None:
    return (event.get("correlation") or {}).get("trace_id")


def load_metadata(filename: str) -> dict[str, Any]:
    return yaml.safe_load((RULES_DIR / filename).read_text(encoding="utf-8"))


class GhostTraceEvaluator:
    """Wraps a pure ``evaluate(ctx) -> dict`` into the LayerTrace evaluator object."""

    rule_id: str
    version: str
    title: str
    rule_file: str
    fn: Callable[[dict[str, Any]], dict[str, Any]]

    def __init__(self) -> None:
        self._metadata = load_metadata(self.rule_file)

    def evaluate_ctx(self, ctx: dict[str, Any]) -> dict[str, Any]:
        result = type(self).fn(ctx)
        result.setdefault("recommendations", list(self._metadata.get("recommendations", [])))
        result.setdefault("verification", list(self._metadata.get("verification_steps", [])))
        return result

    def evaluate(self, context: DiagnosticContext) -> CandidateEvaluation:
        result = self.evaluate_ctx(ctx_dict(context))
        return CandidateEvaluation(
            rule_id=self.rule_id, rule_version=self.version, title=self.title,
            support_level=result["support_level"], score=result.get("score"),
            supporting=result.get("supporting", []), contradicting=result.get("contradicting", []),
            missing=result.get("missing", []), recommendations=result.get("recommendations", []),
            verification=result.get("verification", []), detail=result.get("detail", {}),
            applicable=result["applicable"],
        )


def not_applicable(missing: str) -> dict[str, Any]:
    return {"applicable": False, "support_level": "low", "supporting": [], "contradicting": [], "missing": [missing]}
