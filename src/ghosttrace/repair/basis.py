# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Which diagnosis a patch is based on (spec ``llm-diagnosis-driven-patch``).

An accepted LLM hypothesis drives the patch only when the RCA agreement says it is the same place
as the rules' location (``agrees_with_rules``) or the rules found no location (``rules_insufficient``).
Acceptance already required the causal checks of ``rca/validator.py`` (cited failure, precise
location at the raising frame or its direct caller). Otherwise the rules' top hypothesis is the
basis. Pure function over the stored diagnosis; no model call, no I/O.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal

LLM_BASIS_AGREEMENTS = frozenset({"agrees_with_rules", "rules_insufficient"})


@dataclass(frozen=True)
class DiagnosisBasis:
    source: Literal["rules", "llm"]
    hypothesis_id: str | None
    summary: str | None
    code_location: dict[str, Any] = field(default_factory=dict)
    recommended_action: str | None = None
    agreement: str | None = None
    diagnosis_generated_by: str | None = None
    frame_role: str | None = None  # llm basis: "raising frame" or "direct caller"

    def provenance(self) -> dict[str, Any]:
        """What is stored on the patch (no model text beyond the short summary)."""

        data = asdict(self)
        data["summary"] = (self.summary or "")[:300]
        data["recommended_action"] = (self.recommended_action or "")[:300]
        return data


def _frame_role(hypothesis: dict[str, Any]) -> str | None:
    notes = " ".join((hypothesis.get("validation") or {}).get("notes") or [])
    if "(raising frame)" in notes:
        return "raising frame"
    if "(direct caller of the raising frame)" in notes:
        return "direct caller"
    return None


def diagnosis_basis(hypotheses: list[dict[str, Any]], llm_meta: dict[str, Any] | None,
                    generated_by: str | None) -> DiagnosisBasis:
    agreement = (llm_meta or {}).get("agreement")
    rules_top = next((h for h in hypotheses if h.get("source") != "llm"), {}) if hypotheses else {}
    accepted = [h for h in hypotheses
                if h.get("source") == "llm" and (h.get("validation") or {}).get("accepted") is True]
    if accepted and agreement in LLM_BASIS_AGREEMENTS:
        order = {"raising frame": 0, "direct caller": 1, None: 2}
        pick = min(accepted, key=lambda h: order[_frame_role(h)])
        location = dict(pick.get("code_location") or {})
        # Authorized by the validator: in scope, an existing regular file, on the failing stack.
        location["authorized"] = bool(location.get("file"))
        return DiagnosisBasis(source="llm", hypothesis_id=str(pick.get("id")), summary=pick.get("summary"),
                              code_location=location, recommended_action=pick.get("recommended_next_action"),
                              agreement=agreement, diagnosis_generated_by=generated_by, frame_role=_frame_role(pick))
    return DiagnosisBasis(source="rules", hypothesis_id=str(rules_top.get("id") or rules_top.get("rule_id") or "") or None,
                          summary=rules_top.get("summary"), code_location=dict(rules_top.get("code_location") or {}),
                          agreement=agreement, diagnosis_generated_by=generated_by)
