# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Rules first, then optional LLM hypotheses fused after deterministic validation (FR-04).

Fusion policy (rules stay authoritative):
* accepted LLM hypothesis agreeing with the top rule location → ``rules_and_llm``;
* rules insufficient + accepted LLM hypothesis → at most ``partial`` (never
  ``supported`` from a model alone), ``llm_assisted``;
* rejected hypotheses are kept with their rejection reasons for transparency;
* no model / budget / error → rules only, ``llm.status`` explains why.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from ghosttrace.db.models import Diagnosis, Incident, Target
from ghosttrace.diagnosis.engine import RulesDiagnosisEngine
from ghosttrace.domain.ports import LLMMessage, LLMUnavailable
from ghosttrace.rca.context import PROMPT_VERSION, SYSTEM_PROMPT, build_rca_context
from ghosttrace.rca.llm import llm_provider
from ghosttrace.rca.validator import parse_output, validate

# Reasoning models (e.g. deepseek-flash) spend completion tokens before any visible output;
# 1200 left the answer empty with finish_reason=length on the first real lab run.
RCA_MAX_TOKENS = 4000


async def diagnose_with_optional_llm(
    session: AsyncSession, incident: Incident, *, actor_id: str, job_id: uuid.UUID | None = None,
    use_llm: bool = True, force: bool = False,
) -> tuple[Diagnosis, bool]:
    diagnosis, created = await RulesDiagnosisEngine().diagnose(session, incident, actor_id=actor_id, force=force)
    if not created:
        return diagnosis, created
    if not use_llm:
        diagnosis.llm = {"status": "not_requested"}
        return diagnosis, created
    provider = llm_provider()
    if not provider.available("rca"):
        diagnosis.llm = {"status": "model_unavailable", "note": "rules-only diagnosis"}
        return diagnosis, created
    await fuse_llm(session, incident, diagnosis, job_id=job_id)
    return diagnosis, created


async def fuse_llm(session: AsyncSession, incident: Incident, diagnosis: Diagnosis, *, job_id: uuid.UUID | None) -> None:
    ctx = await build_rca_context(session, incident, diagnosis)
    target = await session.get(Target, incident.target_id) if incident.target_id else None
    try:
        result = await llm_provider().complete(
            [LLMMessage("system", SYSTEM_PROMPT), LLMMessage("user", ctx.text)],
            purpose="rca", max_tokens=RCA_MAX_TOKENS, response_format_json=True, job_id=job_id,
        )
    except LLMUnavailable as exc:
        diagnosis.llm = {"status": "model_unavailable", "error": str(exc)[:300], "prompt_version": PROMPT_VERSION}
        return
    meta: dict[str, Any] = {"status": "ok", "model": result.model, "profile": result.profile,
                            "prompt_version": PROMPT_VERSION, "prompt_tokens": result.prompt_tokens,
                            "completion_tokens": result.completion_tokens, "latency_ms": result.latency_ms,
                            "cost_usd": round(result.cost_usd, 6), "context_truncated": ctx.truncated,
                            "context_files": ctx.snippet_files, "finish_reason": result.raw_finish_reason,
                            "reasoning_tokens": result.reasoning_tokens, "reasoning_present": result.reasoning_present}
    try:
        output = parse_output(result.text)
    except ValueError as exc:
        error = str(exc)
        if result.raw_finish_reason == "length":
            error += f" (output truncated at max_tokens={RCA_MAX_TOKENS})"
        diagnosis.llm = {**meta, "status": "rejected_output", "error": error}
        return
    validations = [validate(h, ctx, target, diagnosis.category) for h in output.hypotheses]
    meta["validation"] = [{"summary": v.hypothesis.summary[:200], "accepted": v.accepted, "reasons": v.reasons}
                          for v in validations]
    accepted = [v for v in validations if v.accepted]
    rule_top = (diagnosis.hypotheses or [{}])[0].get("code_location") or {}
    hypotheses = list(diagnosis.hypotheses)
    for index, v in enumerate(validations):
        h = v.hypothesis
        hypotheses.append({
            "id": f"llm_{index + 1:03d}", "rule_id": None, "summary": h.summary, "title": h.category,
            "support_level": "llm_inference", "code_location": h.code_location.model_dump(),
            "supporting_evidence_ids": h.supporting_evidence_ids,
            "contradicting_evidence_ids": h.contradicting_evidence_ids, "missing_evidence": h.missing_evidence,
            "recommended_next_action": h.recommended_action, "verification": [h.verification_method],
            "risk_level": h.risk_level, "source": "llm", "source_type": "llm_inference",
            "validation": {"accepted": v.accepted, "reasons": v.reasons},
        })
    diagnosis.hypotheses = hypotheses
    if accepted:
        agrees = any(v.hypothesis.code_location.file == rule_top.get("file") for v in accepted)
        if diagnosis.assessment in ("supported", "partial"):
            diagnosis.generated_by = "rules_and_llm"
            meta["agreement"] = "agrees_with_rules" if agrees else "different_location"
        else:
            diagnosis.generated_by = "llm_assisted"
            diagnosis.assessment = "partial"  # a model alone never yields "supported"
            meta["agreement"] = "rules_insufficient"
            if incident.workflow_status == "insufficient_evidence":
                from ghosttrace.incidents import workflow

                await workflow.transition(session, incident, "investigating", actor_id="ghosttrace:rca",
                                          reason="validated LLM hypothesis gives a partial root cause",
                                          basis={"diagnosis_id": str(diagnosis.id)})
    diagnosis.llm = meta
    await session.flush()
