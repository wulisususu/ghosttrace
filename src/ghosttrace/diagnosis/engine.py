# SPDX-License-Identifier: Apache-2.0
# Provenance: upstream-dependency
# Uses (vendored LayerTrace@2c50073, executed unchanged on GhostTrace models):
#   diagnosis/context.py build_context, diagnosis/service.py generate_revision + input_signature,
#   diagnosis/rule_loader.py (schema validation, evaluator registry, version binding),
#   diagnosis/evidence.py (evidence persistence), rules R0–R4.
"""Rules-first diagnosis (PRD FR-04 steps 1, 4, 5, 6).

The revision itself is produced by LayerTrace's ``generate_revision``:
candidate evaluation, support-level ordering, evidence persistence, immutable
revisions and the "insufficient evidence" path. GhostTrace contributes
evaluators R10–R14 (same contract), registers them on LayerTrace's registry,
and enriches the revision with the PRD fields: assessment, category,
structured hypotheses and an authorized code location.
"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ghosttrace._vendor.layertrace.apps.control_plane.diagnosis import evidence as lt_evidence
from ghosttrace._vendor.layertrace.apps.control_plane.diagnosis import rule_loader
from ghosttrace._vendor.layertrace.apps.control_plane.diagnosis import service as lt_service
from ghosttrace._vendor.layertrace.apps.control_plane.diagnosis.context import build_context
from ghosttrace.audit import chain
from ghosttrace.db.models import Diagnosis, Event, Evidence, Incident, Target
from ghosttrace.diagnosis.config_location import locate_declaration
from ghosttrace.incidents import workflow
from ghosttrace.incidents.detection import RULE_CATEGORY
from ghosttrace.security.source_scope import resolve_authorized_file, runtime_path_candidates

VENDOR_RULES_DIR = Path(lt_service.__file__).resolve().parents[3] / "rules"
GT_RULES_DIR = Path(__file__).resolve().parents[3] / "rules"

rule_loader.EVALUATOR_REGISTRY.update({
    "r10_code_exception": "ghosttrace.diagnosis.evaluators.r10_code_exception",
    "r11_connection_refused": "ghosttrace.diagnosis.evaluators.r11_connection_refused",
    "r12_service_unavailable": "ghosttrace.diagnosis.evaluators.r12_service_unavailable",
    "r13_tool_loop": "ghosttrace.diagnosis.evaluators.r13_tool_loop",
    "r14_blocked_tool": "ghosttrace.diagnosis.evaluators.r14_blocked_tool",
})
# Evidence summaries keep LayerTrace's allow-list plus GhostTrace's normalized fields.
_GT_SUMMARY_KEYS = (
    "exception_type", "exception_message", "stack_frames", "stack_hash", "url_path", "http_method",
    "span_name", "span_kind", "decision", "executed", "rule_id", "rule_ids", "target_address",
    "repeat_count", "status_code", "service_name",
)
lt_evidence._EVENT_SUMMARY_KEYS = tuple(  # type: ignore[assignment]
    dict.fromkeys(lt_evidence._EVENT_SUMMARY_KEYS + _GT_SUMMARY_KEYS)
)


def load_all_rules(_ignored: Path | None = None) -> list[Any]:
    """LayerTrace R0–R4 + GhostTrace R10–R14, all validated by LayerTrace's loader."""

    return rule_loader.load_rules(VENDOR_RULES_DIR) + rule_loader.load_rules(GT_RULES_DIR)


# The vendored revision service resolves rules through its module-level ``load_rules``.
lt_service.load_rules = load_all_rules  # type: ignore[assignment]

CODE_RULES = {"R10"}
CONFIG_RULES = {"R11"}
NEXT_ACTION = {
    "R10": "reproduce_in_lab",
    "R11": "reproduce_in_lab",
    "R12": "observe_dependency_health",
    "R13": "add_loop_guard",
    "R14": "review_untrusted_source",
    "R3": "inspect_tool_service",
}


def map_code_location(raw: dict[str, Any] | None, target: Target | None) -> dict[str, Any] | None:
    """Map a runtime stack frame to a path inside the target repository, if authorized."""

    if not raw:
        return None
    path = str(raw.get("file", ""))
    location: dict[str, Any] = {"runtime_path": path, "line": raw.get("line"), "function": raw.get("function"),
                                "repository": target.name if target else None, "file": None, "authorized": False}
    if target is None:
        return location
    allowed = list(target.allowed_paths)
    for rel in runtime_path_candidates(path, allowed):
        # Segment-wise scope + AI Aegis canonicalisation + a real regular file in the code reference.
        if resolve_authorized_file(target.code_ref, rel, allowed) is not None:
            location.update({"file": rel, "authorized": True, "exists_in_code_ref": True})
            return location
    return location


def assess(candidates: list[dict[str, Any]]) -> str:
    if not candidates:
        return "insufficient_evidence"
    top = candidates[0]
    supporting, contradicting = len(top.get("supporting", [])), len(top.get("contradicting", []))
    if contradicting and contradicting >= supporting:
        return "contradicted"
    if top["support_level"] == "high" and not contradicting and not top.get("missing"):
        return "supported"
    if top["support_level"] in ("high", "medium"):
        return "partial"
    return "insufficient_evidence"


class RulesDiagnosisEngine:
    """DiagnosisEngine port implementation (rules only; LLM fusion lives in ghosttrace.rca)."""

    async def diagnose(self, session: AsyncSession, incident: Incident, *, actor_id: str,
                       force: bool = False) -> tuple[Diagnosis, bool]:
        """Return (diagnosis, created). No new revision when inputs did not change."""

        if incident.workflow_status == "detected":
            await workflow.transition(session, incident, "investigating", actor_id=actor_id,
                                      reason="diagnosis requested")
        context = await build_context(session, incident)
        rules = load_all_rules()
        signature = lt_service.input_signature(context, rules)  # type: ignore[arg-type]
        latest = (await session.execute(select(Diagnosis).where(Diagnosis.incident_id == incident.id)
                                        .order_by(Diagnosis.revision.desc()).limit(1))).scalar_one_or_none()
        if latest is not None and latest.input_signature == signature and not force:
            return latest, False
        diagnosis = await lt_service.generate_revision(session, incident, context=context)
        assert diagnosis is not None
        await self._enrich(session, incident, diagnosis)
        await chain.append(session, actor_id=actor_id, action="diagnosis.created", entity_type="diagnosis",
                           entity_id=diagnosis.id, decision=diagnosis.assessment,
                           details={"incident_id": str(incident.id), "revision": diagnosis.revision,
                                    "category": diagnosis.category, "generated_by": diagnosis.generated_by})
        if diagnosis.assessment == "insufficient_evidence" and incident.workflow_status == "investigating":
            await workflow.transition(session, incident, "insufficient_evidence", actor_id=actor_id,
                                      reason="rules found no supported root cause",
                                      basis={"diagnosis_id": str(diagnosis.id), "missing": diagnosis.missing_evidence[:5]})
        elif diagnosis.assessment != "insufficient_evidence" and incident.workflow_status == "insufficient_evidence":
            await workflow.transition(session, incident, "investigating", actor_id=actor_id,
                                      reason="new evidence produced a candidate root cause",
                                      basis={"diagnosis_id": str(diagnosis.id)})
        return diagnosis, True

    async def _enrich(self, session: AsyncSession, incident: Incident, diagnosis: Diagnosis) -> None:
        target = await session.get(Target, incident.target_id) if incident.target_id else None
        persisted = set(diagnosis.supporting_evidence_ids) | set(diagnosis.contradicting_evidence_ids)
        hypotheses: list[dict[str, Any]] = []
        for index, cand in enumerate(diagnosis.candidates[:3]):
            detail = cand.get("detail") or {}
            location = None
            for frame in reversed(detail.get("stack_frames") or []):
                mapped = map_code_location(frame, target)
                if mapped and mapped.get("authorized"):
                    location = mapped  # deepest frame inside the target's allowed paths
                    break
            location = location or map_code_location(detail.get("code_location"), target)
            missing = [m for m in cand.get("missing", []) if m]
            if location is None and cand["rule_id"] in CONFIG_RULES and detail.get("target_addresses"):
                # Requirement 1 of mcp-config-repair: the authorized line that declares the refused address.
                location = locate_declaration(target, list(detail["target_addresses"]))
                if location is None:
                    missing.append("configuration declaring " + ", ".join(map(str, detail["target_addresses"]))
                                   + " in the target's authorized files")
            supporting = [e for e in cand.get("supporting", []) if uuid.UUID(e) in persisted]
            contradicting = [e for e in cand.get("contradicting", []) if uuid.UUID(e) in persisted]
            hypotheses.append({
                "id": f"hyp_{index + 1:03d}",
                "rule_id": cand["rule_id"],
                "summary": "; ".join(detail.get("reasons", [])) or cand.get("title"),
                "title": cand.get("title"),
                "support_level": cand["support_level"],
                "code_location": location,
                "supporting_evidence_ids": supporting,
                "contradicting_evidence_ids": contradicting,
                "missing_evidence": missing,
                "recommended_next_action": NEXT_ACTION.get(cand["rule_id"], "investigate"),
                "verification": cand.get("verification", []),
                "source": "rules",
            })
        diagnosis.hypotheses = hypotheses
        diagnosis.assessment = assess(diagnosis.candidates)
        top = diagnosis.candidates[0] if diagnosis.candidates else None
        diagnosis.category = RULE_CATEGORY.get(top["rule_id"]) if top else None
        if top and top["rule_id"] in CODE_RULES | CONFIG_RULES and hypotheses and not (
            hypotheses[0]["code_location"] or {}).get("authorized", top["rule_id"] in CONFIG_RULES):
            # A code fault must point into the authorized repository before repair may start.
            diagnosis.assessment = "partial" if diagnosis.assessment == "supported" else diagnosis.assessment
            hypotheses[0]["missing_evidence"].append("stack frame inside the target's allowed paths")
        diagnosis.generated_by = "rules_only"
        diagnosis.status = ("ready_for_reproduction"
                            if diagnosis.assessment in ("supported", "partial") and top and top["rule_id"] in CODE_RULES | CONFIG_RULES
                            else "ready")
        await self._annotate_evidence(session, diagnosis, hypotheses)
        await session.flush()

    async def _annotate_evidence(self, session: AsyncSession, diagnosis: Diagnosis, hypotheses: list[dict[str, Any]]) -> None:
        ids = list(set(diagnosis.supporting_evidence_ids) | set(diagnosis.contradicting_evidence_ids))
        if not ids:
            return
        rows = (await session.execute(select(Evidence).where(Evidence.id.in_(ids)))).scalars().all()
        events = {e.id: e for e in (await session.execute(select(Event).where(Event.id.in_(ids)))).scalars()}
        location = (hypotheses[0]["code_location"] if hypotheses else None) or {}
        for row in rows:
            event = events.get(row.id)
            if event is None:
                continue
            row.checksum = event.payload_digest
            row.source_type = event.source_type
            p = event.payload or {}
            if event.type == "exception.recorded":
                from ghosttrace.diagnosis.evaluators.r10_code_exception import application_frame

                frame = application_frame(p.get("stack_frames") or []) or (p.get("stack_frames") or [{}])[-1]
                where = location.get("file") or frame.get("file")
                row.claim = f"{p.get('exception_type')} raised in {frame.get('function')} ({where}:{frame.get('line')})"
                row.location = {"file": location.get("file"), "line": frame.get("line"),
                                "function": frame.get("function"), "runtime_path": frame.get("file")}
            elif event.type in ("http.request.failed", "http.unavailable"):
                row.claim = f"{event.service} answered HTTP {p.get('http_status')} to {p.get('http_method')} {p.get('url_path')}"
            elif event.type == "tool.failed":
                row.claim = f"tool {p.get('tool_name')} failed ({p.get('error_class')}) in {event.service}"
            elif event.type == "dependency.connection_refused":
                row.claim = f"{event.service} could not connect to {p.get('target_address')}"
            elif event.type.startswith("security."):
                row.claim = f"{p.get('decision', 'deny')} {p.get('tool_name')} (executed={p.get('executed', False)})"
            elif event.type.startswith("task."):
                row.claim = f"task {event.type.split('.', 1)[1]} ({p.get('error_class') or 'ok'})"
            else:
                row.claim = event.type
