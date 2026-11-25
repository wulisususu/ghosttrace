# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Deterministic validation of LLM root-cause hypotheses (PRD FR-04 step 4, R-07).

A hypothesis is accepted only if every cited evidence id exists in the
incident's evidence set (same project, same window), the code location is
inside the target's allowed paths and refers to an existing line, and its
category does not contradict the deterministic rule result.

Causal evidence (spec ``rca-causal-evidence``): it must also cite the observed
failure, and a Python location must be precise, self-consistent and lie at the
point of failure recorded in the stack frames: the raising application frame or
its direct application caller. An in-scope, existing line the failing request
never executed is not a root cause, and neither is an outer frame (middleware,
dispatcher) that only passed the call on.
"""

from __future__ import annotations

import ast
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

from ghosttrace.db.models import Target
from ghosttrace.rca.context import FailureFrame, RCAContext
from ghosttrace.security.source_scope import (
    path_in_scope,
    resolve_authorized_file,
    runtime_path_candidates,
)

MAX_CAUSAL_DEPTH = 1  # raising frame (0) or its direct application caller (1)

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


def function_spans(source: str) -> list[tuple[str, int, int]]:
    """``(name, first_line, last_line)`` of every function/method; raises ``SyntaxError``."""

    spans: list[tuple[str, int, int]] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            first = min([node.lineno, *(d.lineno for d in node.decorator_list)])
            spans.append((node.name, first, node.end_lineno or node.lineno))
    return spans


def enclosing_function(spans: list[tuple[str, int, int]], line: int) -> tuple[str, int, int] | None:
    """Innermost function whose span contains ``line``."""

    inside = [s for s in spans if s[1] <= line <= s[2]]
    return min(inside, key=lambda s: s[2] - s[1]) if inside else None


def _short(name: str | None) -> str | None:
    return name.rsplit(".", 1)[-1].strip() if name else None


def on_failing_path(file: str, line: int | None, function: str | None, frames: list[FailureFrame],
                    spans: list[tuple[str, int, int]]) -> FailureFrame | None:
    """The failing frame this location belongs to (the one nearest the point of failure): same file and
    same line, same innermost function span, or same function name. ``None`` if off the failing path."""

    wanted = enclosing_function(spans, line) if line is not None else None
    hits: list[FailureFrame] = []
    for frame in frames:
        if frame.file != file:
            continue
        if line is not None and frame.line == line:
            hits.append(frame)
        elif wanted is not None and frame.line is not None and enclosing_function(spans, frame.line) == wanted:
            hits.append(frame)
        elif line is None and function and _short(frame.function) == _short(function):
            hits.append(frame)
    return min(hits, key=lambda f: f.depth) if hits else None


def _causal_reasons(loc: LLMCodeLocation, path: Path, ctx: RCAContext, notes: list[str]) -> list[str]:
    """R1–R3 for a Python location that resolved to an authorized file."""

    assert loc.file is not None
    try:
        spans = function_spans(path.read_text(encoding="utf-8", errors="replace"))
    except SyntaxError:
        return [f"{loc.file} cannot be parsed, so the location cannot be checked against the failing stack"]
    reasons: list[str] = []
    if loc.line is None and not loc.function:
        reasons.append(f"code location {loc.file} names neither a line nor a function")
    if loc.line is not None and loc.function:
        owner = enclosing_function(spans, loc.line)
        if owner is None or owner[0] != _short(loc.function):
            reasons.append(f"line {loc.line} of {loc.file} is not inside function {_short(loc.function)!r}")
    if not ctx.failure_frames:
        reasons.append("no recorded stack frames connect this code location to the failure")
    elif not reasons:
        frame = on_failing_path(loc.file, loc.line, loc.function, ctx.failure_frames, spans)
        if frame is None:
            path_files = sorted({f"{f.file}:{f.line}" for f in ctx.failure_frames})[:6]
            reasons.append(f"code location {loc.file}:{loc.line or loc.function} is not on the failing call path "
                           f"(recorded frames: {path_files})")
        elif frame.depth > MAX_CAUSAL_DEPTH:
            reasons.append(f"code location {loc.file}:{loc.line or loc.function} is an outer frame on the failing stack "
                           f"({frame.depth} application frames above where it failed); a frame that only passes the "
                           f"call on is not accepted as the root cause")
        else:
            where = "raising frame" if frame.depth == 0 else "direct caller of the raising frame"
            notes.append(f"on the failing call path ({where}): {frame.file}:{frame.line} in {frame.function} "
                         f"(evidence {frame.evidence_id})")
    return reasons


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
    elif ctx.failure_evidence_ids and not set(hypothesis.supporting_evidence_ids) & ctx.failure_evidence_ids:
        reasons.append("supporting evidence does not include any observed failure event")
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
            elif loc.file.endswith(".py"):
                reasons.extend(_causal_reasons(loc, path, ctx, notes))
    if rule_category and hypothesis.supporting_evidence_ids:
        family = _family(hypothesis.category)
        if family and rule_category not in family:
            reasons.append(f"category '{hypothesis.category}' contradicts rule result '{rule_category}'")
    return ValidationResult(hypothesis=hypothesis, accepted=not reasons, reasons=reasons, notes=notes)


def same_place(loc: LLMCodeLocation, rule_loc: dict[str, object], target: Target | None) -> bool:
    """An LLM location agrees with the rules' location only if it is the same place: same file and
    the same line or the same innermost function (spec R5). Same file alone is not agreement."""

    rule_file, rule_line = rule_loc.get("file"), rule_loc.get("line")
    if not loc.file or loc.file != rule_file:
        return False
    if loc.line is not None and loc.line == rule_line:
        return True
    if target is None or not isinstance(rule_line, int) or loc.line is None:
        return bool(loc.function and _short(loc.function) == _short(str(rule_loc.get("function") or "")))
    path = resolve_authorized_file(target.code_ref, loc.file, list(target.allowed_paths))
    if path is None:
        return False
    try:
        spans = function_spans(path.read_text(encoding="utf-8", errors="replace"))
    except SyntaxError:
        return False
    here, there = enclosing_function(spans, loc.line), enclosing_function(spans, rule_line)
    return here is not None and here == there
