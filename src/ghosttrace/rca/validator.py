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
from pathlib import Path
from typing import Literal

from aegis.utils.security import PathTraversalError, secure_path_join
from pydantic import BaseModel, Field, ValidationError

from ghosttrace.db.models import Target
from ghosttrace.rca.context import RCAContext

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


def parse_output(text: str) -> LLMOutput:
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("no JSON object in model output")
    try:
        return LLMOutput.model_validate(json.loads(text[start:end + 1]))
    except (json.JSONDecodeError, ValidationError) as exc:
        raise ValueError(f"model output does not match the hypothesis schema: {type(exc).__name__}") from exc


def _family(category: str) -> set[str]:
    lowered = category.lower()
    return {key for key, words in CATEGORY_FAMILIES.items() if any(w in lowered for w in words)}


def validate(hypothesis: LLMHypothesis, ctx: RCAContext, target: Target | None,
             rule_category: str | None) -> ValidationResult:
    reasons: list[str] = []
    cited = hypothesis.supporting_evidence_ids + hypothesis.contradicting_evidence_ids
    unknown = [e for e in cited if e not in ctx.evidence_ids]
    if unknown:
        reasons.append(f"cites evidence ids that do not exist for this incident: {unknown[:5]}")
    if not hypothesis.supporting_evidence_ids:
        reasons.append("no supporting evidence cited")
    loc = hypothesis.code_location
    if loc.file:
        if target is None or not any(loc.file.startswith(str(p)) for p in ctx.allowed_paths):
            reasons.append(f"code location {loc.file} is outside the target's allowed paths")
        else:
            try:
                path = Path(secure_path_join(Path(target.code_ref), loc.file))
                if not path.is_file():
                    reasons.append(f"code location {loc.file} does not exist")
                elif loc.line is not None and loc.line > len(path.read_text(encoding="utf-8", errors="replace").splitlines()):
                    reasons.append(f"line {loc.line} is beyond the end of {loc.file}")
            except (PathTraversalError, ValueError):
                reasons.append("code location fails path canonicalization")
    if rule_category and hypothesis.supporting_evidence_ids:
        family = _family(hypothesis.category)
        if family and rule_category not in family:
            reasons.append(f"category '{hypothesis.category}' contradicts rule result '{rule_category}'")
    return ValidationResult(hypothesis=hypothesis, accepted=not reasons, reasons=reasons)
