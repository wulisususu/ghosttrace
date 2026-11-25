# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Deterministic validation of LLM root-cause hypotheses (PRD FR-04 step 4, R-07).

A hypothesis is accepted only if every cited evidence id exists in the
incident's evidence set (same project, same window), the code location is
inside the target's allowed paths and refers to an existing line, and its
category does not contradict the deterministic rule result.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

from ghosttrace.db.models import Target
from ghosttrace.rca.context import RCAContext
from ghosttrace.security.source_scope import (
    path_in_scope,
    resolve_authorized_file,
    runtime_path_candidates,
)

CATEGORY_FAMILIES = {
    "application.code_exception": {"application", "code", "bug", "code_exception", "application.code_exception"},
    "dependency.unavailable": {"dependency", "unavailable", "availability", "dependency.unavailable"},
    "dependency.connection_refused": {"dependency", "configuration", "network", "connection", "dependency.connection_refused"},
    "agent.tool_loop": {"agent", "loop", "agent.tool_loop"},
    "security.blocked_tool": {"security", "injection", "security.blocked_tool"},
}


class LLMCodeLocation(BaseModel):
    file: str | None = None
    line: int | None = Field(default=None, ge=1)
    function: str | None = None


class LLMHypothesis(BaseModel):
    summary: str = Field(min_length=3, max_length=2000)
    category: str = Field(min_length=2, max_length=100)
    code_location: LLMCodeLocation = Field(default_factory=LLMCodeLocation)
    supporting_evidence_ids: list[str] = Field(default_factory=list, max_length=50)
    contradicting_evidence_ids: list[str] = Field(default_factory=list, max_length=50)
    missing_evidence: list[str] = Field(default_factory=list, max_length=20)
    verification_method: str = Field(default="", max_length=2000)
    risk_level: Literal["low", "medium", "high"] = "medium"
    recommended_action: str = Field(default="", max_length=1000)


class LLMOutput(BaseModel):
    hypotheses: list[LLMHypothesis] = Field(default_factory=list, max_length=5)
    missing: list[str] = Field(default_factory=list)


@dataclass
class ValidationResult:
    hypothesis: LLMHypothesis
    accepted: bool
    reasons: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)  # non-rejecting facts, e.g. a mapped runtime path


class InvalidJSON(ValueError):
    """The model output holds no decodable JSON object."""


class SchemaInvalid(ValueError):
    """Decodable JSON that does not match ``LLMOutput``; carries field paths only, never values."""

    def __init__(self, paths: list[str]) -> None:
        self.paths = paths
        super().__init__("model output does not match the hypothesis schema: " + ", ".join(paths))


def _error_paths(exc: ValidationError, limit: int = 5) -> list[str]:
    paths: list[str] = []
    for error in exc.errors():
        path = ".".join(str(part) for part in error.get("loc", ())) or "(root)"
        if path[:80] not in paths:
            paths.append(path[:80])
    return paths[:limit]


def parse_output(text: str) -> LLMOutput:
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise InvalidJSON("no JSON object in model output")
    try:
        data = json.loads(text[start:end + 1])
    except json.JSONDecodeError as exc:
        raise InvalidJSON("model output is not valid JSON") from exc
    try:
        return LLMOutput.model_validate(data)
    except ValidationError as exc:
        raise SchemaInvalid(_error_paths(exc)) from exc


def _family(category: str) -> set[str]:
    lowered = category.lower()
    return {key for key, words in CATEGORY_FAMILIES.items() if any(w in lowered for w in words)}


def validate(hypothesis: LLMHypothesis, ctx: RCAContext, target: Target | None,
             rule_category: str | None) -> ValidationResult:
    reasons: list[str] = []
    notes: list[str] = []
    cited = hypothesis.supporting_evidence_ids + hypothesis.contradicting_evidence_ids
    unknown = [e for e in cited if e not in ctx.evidence_ids]
    if unknown:
        reasons.append(f"cites evidence ids that do not exist for this incident: {unknown[:5]}")
    if not hypothesis.supporting_evidence_ids:
        reasons.append("no supporting evidence cited")
    loc = hypothesis.code_location
    if loc.file and loc.file.startswith("/") and target is not None:
        # A container path from a stack frame (e.g. /app/src/x.py): map it with the same deterministic
        # rule the diagnosis engine uses for frames. The result must still be in scope and a real file.
        mapped = next((rel for rel in runtime_path_candidates(loc.file, ctx.allowed_paths)
                       if resolve_authorized_file(target.code_ref, rel, ctx.allowed_paths) is not None), None)
        if mapped is not None:
            notes.append(f"runtime path {loc.file[:200]} mapped to repository path {mapped}")
            loc.file = mapped
    if loc.file:
        if target is None or not path_in_scope(loc.file, ctx.allowed_paths):
            reasons.append(f"code location {loc.file} is outside the target's allowed paths")
        else:
            path = resolve_authorized_file(target.code_ref, loc.file, ctx.allowed_paths)
            if path is None:
                reasons.append(f"code location {loc.file} is not an existing regular file in the target's code")
            elif loc.line is not None and loc.line > len(path.read_text(encoding="utf-8", errors="replace").splitlines()):
                reasons.append(f"line {loc.line} is beyond the end of {loc.file}")
    if rule_category and hypothesis.supporting_evidence_ids:
        family = _family(hypothesis.category)
        if family and rule_category not in family:
            reasons.append(f"category '{hypothesis.category}' contradicts rule result '{rule_category}'")
    return ValidationResult(hypothesis=hypothesis, accepted=not reasons, reasons=reasons, notes=notes)
