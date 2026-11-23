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
from ghosttrace.domain.ports import LLMMessage, LLMResult
from ghosttrace.rca.context import PROMPT_VERSION, SYSTEM_PROMPT, RCAContext, build_rca_context
from ghosttrace.rca.llm import llm_provider
from ghosttrace.rca.outcome import RCA_MAX_ATTEMPTS, RcaRun, run_attempts
from ghosttrace.rca.validator import same_place, validate

# Reasoning models (e.g. deepseek-flash) spend completion tokens before any visible output;
# 1200 left the answer empty with finish_reason=length on the first real lab run.
RCA_MAX_TOKENS = 4000
REPAIR_NOTE = ("\n\nYOUR PREVIOUS ANSWER WAS REJECTED ({status}: {error}). "
               "Reply with exactly one JSON object matching the schema and nothing else.")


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
        diagnosis.llm = {"status": "model_unavailable", "reason": "no_profile", "note": "rules-only diagnosis"}
        return diagnosis, created
    await fuse_llm(session, incident, diagnosis, job_id=job_id)
    return diagnosis, created


def _summary(run: RcaRun) -> dict[str, Any]:
    """Totals over all attempts; keeps the pre-fix keys so existing readers keep working."""

    attempts = run.attempts
    reasoning = [a["reasoning_tokens"] for a in attempts if a["reasoning_tokens"] is not None]
    meta: dict[str, Any] = {
        "status": run.status, "prompt_version": PROMPT_VERSION,
        "model": run.result.model if run.result else None, "profile": run.result.profile if run.result else None,
        "max_attempts": RCA_MAX_ATTEMPTS, "attempts": attempts,
        "prompt_tokens": sum(a["prompt_tokens"] for a in attempts),
        "completion_tokens": sum(a["completion_tokens"] for a in attempts),
        "reasoning_tokens": sum(reasoning) if reasoning else None,
        "reasoning_present": any(a["reasoning_present"] for a in attempts),
        "latency_ms": sum(a["latency_ms"] for a in attempts),
        "cost_usd": round(sum(a["cost_usd"] for a in attempts), 6),
        "finish_reason": attempts[-1]["finish_reason"] if attempts else None,
    }
    if run.reason:
        meta["reason"] = run.reason
    if run.status != "ok":
        meta["error"] = run.error
    return meta


async def fuse_llm(session: AsyncSession, incident: Incident, diagnosis: Diagnosis, *, job_id: uuid.UUID | None) -> None:
    contexts: dict[str, RCAContext] = {"full": await build_rca_context(session, incident, diagnosis)}
    variants: list[str] = []

    async def call(attempt: int, previous: dict[str, Any] | None) -> LLMResult:
        # Truncated / empty answers retry with less to read; malformed answers get a fixed repair note
        # naming the error class and field paths only (the model's earlier output is never sent back).
        variant = "compact" if previous is not None and previous["status"] in ("truncated", "empty_output") else "full"
        if variant not in contexts:
            contexts[variant] = await build_rca_context(session, incident, diagnosis, compact=True)
        user = contexts[variant].text
        if previous is not None and previous["status"] in ("invalid_json", "schema_invalid"):
            user += REPAIR_NOTE.format(status=previous["status"], error=previous["error"] or "")
        variants.append(variant)
        return await llm_provider().complete(
            [LLMMessage("system", SYSTEM_PROMPT), LLMMessage("user", user)],
            purpose="rca", max_tokens=RCA_MAX_TOKENS, response_format_json=True, job_id=job_id,
        )

    run = await run_attempts(call, max_tokens=RCA_MAX_TOKENS)
    for record, variant in zip(run.attempts, variants, strict=False):
        record["context_variant"] = variant
    meta = _summary(run)
    profile = llm_provider().profile_for("rca")
    meta["rca_reasoning"] = profile.rca_reasoning if profile else None
    if run.status != "ok" or run.output is None:
        diagnosis.llm = meta  # rules diagnosis stays the result
        await _audit_fusion(session, diagnosis, meta)
        return
    ctx = contexts[variants[-1]]
    meta.update(context_truncated=ctx.truncated, context_files=ctx.snippet_files)
    output = run.output
    target = await session.get(Target, incident.target_id) if incident.target_id else None
    validations = [validate(h, ctx, target, diagnosis.category) for h in output.hypotheses]
    meta["validation"] = [{"summary": v.hypothesis.summary[:200], "accepted": v.accepted, "reasons": v.reasons,
                           "notes": v.notes} for v in validations]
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
            "validation": {"accepted": v.accepted, "reasons": v.reasons, "notes": v.notes},
        })
    diagnosis.hypotheses = hypotheses
    if accepted:
        agrees = any(same_place(v.hypothesis.code_location, rule_top, target) for v in accepted)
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
    await _audit_fusion(session, diagnosis, meta)


async def _audit_fusion(session: AsyncSession, diagnosis: Diagnosis, meta: dict[str, Any]) -> None:
    """Record what the model added to the diagnosis (status, agreement, resulting rule assessment)."""

    from ghosttrace.audit import chain

    await chain.append(session, actor_id="ghosttrace:rca", action="diagnosis.llm_fused", entity_type="diagnosis",
                       entity_id=diagnosis.id, decision=str(meta.get("agreement") or meta.get("status")),
                       details={"llm_status": meta.get("status"), "agreement": meta.get("agreement"),
                                "assessment": diagnosis.assessment, "generated_by": diagnosis.generated_by,
                                "model": meta.get("model"),
                                "accepted": sum(1 for v in meta.get("validation", []) if v.get("accepted"))})
