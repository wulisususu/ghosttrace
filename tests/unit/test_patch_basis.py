# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Diagnosis basis of a patch (spec ``llm-diagnosis-driven-patch``)."""

from __future__ import annotations

from typing import Any

import pytest

from ghosttrace.repair.basis import diagnosis_basis

RULES = {"id": "hyp_r10", "rule_id": "R10", "source": "rules", "summary": "Application code exception",
         "code_location": {"file": "src/a/views.py", "line": 16, "function": "build", "authorized": True}}


def llm(n: int, accepted: bool, role: str | None = None, file: str = "src/a/views.py", line: int = 16) -> dict[str, Any]:
    notes = [f"on the failing call path ({role}): {file}:{line} in build (evidence e)"] if role else []
    return {"id": f"llm_{n:03d}", "source": "llm", "summary": f"cause {n}", "recommended_next_action": f"fix {n}",
            "code_location": {"file": file, "line": line, "function": "build"},
            "validation": {"accepted": accepted, "reasons": [] if accepted else ["off path"], "notes": notes}}


@pytest.mark.parametrize("agreement", ["agrees_with_rules", "rules_insufficient"])
def test_accepted_llm_hypothesis_drives_the_patch(agreement: str) -> None:
    basis = diagnosis_basis([RULES, llm(1, True, "raising frame")], {"agreement": agreement}, "rules_and_llm")
    assert basis.source == "llm" and basis.hypothesis_id == "llm_001" and basis.frame_role == "raising frame"
    assert basis.code_location["authorized"] is True and basis.recommended_action == "fix 1"
    assert basis.provenance()["agreement"] == agreement


def test_raising_frame_is_preferred_over_the_direct_caller() -> None:
    hyps = [RULES, llm(1, True, "direct caller of the raising frame", file="src/a/routes.py", line=3),
            llm(2, True, "raising frame")]
    basis = diagnosis_basis(hyps, {"agreement": "agrees_with_rules"}, "rules_and_llm")
    assert basis.hypothesis_id == "llm_002" and basis.frame_role == "raising frame"
    only_caller = diagnosis_basis([RULES, hyps[1]], {"agreement": "rules_insufficient"}, "llm_assisted")
    assert only_caller.frame_role == "direct caller" and only_caller.code_location["file"] == "src/a/routes.py"


@pytest.mark.parametrize("hyps, meta", [
    ([RULES, llm(1, False)], {"agreement": "agrees_with_rules"}),          # rejected is never a basis
    ([RULES, llm(1, True, "raising frame")], {"agreement": "different_location"}),  # rules are authoritative
    ([RULES, llm(1, True, "raising frame")], {}),                           # no agreement recorded
    ([RULES, llm(1, True, "raising frame")], None),                         # no LLM run
    ([RULES], {"agreement": "agrees_with_rules"}),
])
def test_rules_stay_the_basis_otherwise(hyps: list[dict[str, Any]], meta: dict[str, Any] | None) -> None:
    basis = diagnosis_basis(hyps, meta, "rules_only")
    assert basis.source == "rules" and basis.hypothesis_id == "hyp_r10"
    assert basis.code_location == RULES["code_location"]


def test_provenance_truncates_model_text() -> None:
    long = llm(1, True, "raising frame")
    long["summary"] = "x" * 5000
    data = diagnosis_basis([RULES, long], {"agreement": "agrees_with_rules"}, "rules_and_llm").provenance()
    assert len(data["summary"]) == 300 and data["source"] == "llm"


def test_empty_diagnosis_has_an_empty_rules_basis() -> None:
    basis = diagnosis_basis([], None, None)
    assert basis.source == "rules" and basis.hypothesis_id is None and basis.code_location == {}
