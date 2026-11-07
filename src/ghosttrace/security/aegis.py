# SPDX-License-Identifier: Apache-2.0
# Provenance: upstream-dependency
# Uses: ai-aegis 1.0.3 (unmodified, in-process):
#   A1 aegis.app.services.pretool_pipeline (run_pretool_pipeline, PreToolContext, SessionDriftStore)
#   A2 aegis.app.services.immune_learning (ImmuneMatcher)
#   A3 aegis.core.tool_permissions.engine (evaluate_tool_call)
#   A4 aegis.guardian.runtime (GuardianModel, analyze)
#   A5 aegis.core.modes.local.local_analyzer (LocalAnalyzer + community rules)
"""AI Aegis security provider for GhostTrace's tool-execution boundary.

Decision = the most restrictive of:

1. Aegis permission engine verdict for the tool (registry in Aegis format);
2. Aegis five-stage pre-tool pipeline (Boundary → Capability → Radius → Drift →
   Friction) on the concrete arguments, headless so ``confirm`` escalates to
   ``block`` unless GhostTrace's policy routes it to human confirmation;
3. GhostTrace fusion rule: when Aegis' detectors (Guardian ML + community
   rules) flag the *untrusted* context that preceded the call (tool results,
   order notes) and the tool is sensitive, deny.

Untrusted text only ever feeds detectors; it never changes policy.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from aegis.app.services.immune_learning import ImmuneMatcher
from aegis.app.services.pretool_pipeline import (
    PipelineConfig,
    PreToolContext,
    SessionDriftStore,
    run_pretool_pipeline,
)
from aegis.core.tool_permissions.engine import evaluate_tool_call

from ghosttrace.domain.ports import SecurityDecision, ToolActionRequest
from ghosttrace.security.policy import PolicySet, ToolPolicy

logger = logging.getLogger(__name__)
_RESTRICTIVENESS = {"allow": 0, "ask": 1, "deny": 2, "error": 3}
MAX_SCAN_CHARS = 4000
MAX_SCANNED_TEXTS = 6


def action_digest(tool_name: str, arguments: Mapping[str, Any]) -> str:
    canonical = json.dumps({"tool": tool_name, "args": arguments}, sort_keys=True, default=str)
    return "sha256:" + hashlib.sha256(canonical.encode()).hexdigest()


class AegisDetectors:
    """Lazy holder for the Guardian model and the local rule analyzer (A4, A5)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._guardian: Any = None
        self._analyzer: Any = None
        self.error: str | None = None

    def _load(self) -> None:
        with self._lock:
            if self._guardian is not None or self.error is not None:
                return
            try:
                logging.getLogger("aegis").setLevel(logging.ERROR)
                from aegis.core.modes.local.local_analyzer import LocalAnalyzer
                from aegis.guardian.runtime import GuardianModel, bundled_model_path
                from aegis.models.config_models import LocalModeConfig

                self._guardian = GuardianModel.load(bundled_model_path())
                self._analyzer = LocalAnalyzer(LocalModeConfig())
            except Exception as exc:  # pragma: no cover - only on broken installs
                self.error = f"{type(exc).__name__}: {exc}"
                logger.error("AI Aegis detectors unavailable: %s", self.error)

    def scan(self, text: str, *, direction: str = "incoming") -> dict[str, Any]:
        self._load()
        if self.error is not None:
            raise RuntimeError(self.error)
        from aegis.guardian.runtime import analyze

        sample = text[:MAX_SCAN_CHARS]
        guardian = analyze(sample, self._guardian, direction=direction)
        detections = self._analyzer.analyze_prompt(sample)
        rule_ids = [d.rule_id for d in detections]
        if guardian["is_threat"]:
            rule_ids.append("aegis_guardian_model")
        threat_types = sorted(
            {str(d.threat_type) for d in detections}
            | ({str(guardian["threat_type"])} if guardian["is_threat"] else set())
        )
        risk = max([guardian["risk_score"] if guardian["is_threat"] else 0] + [int(d.risk_score) for d in detections])
        return {
            "is_threat": bool(guardian["is_threat"] or detections),
            "rule_ids": rule_ids,
            "threat_types": threat_types,
            "risk_score": risk,
            "guardian": {
                "is_threat": guardian["is_threat"],
                "risk_score": guardian["risk_score"],
                "threat_type": guardian["threat_type"],
            },
        }


class AegisSecurityProvider:
    """In-process AI Aegis (pinned ai-aegis==1.0.3)."""

    name = "aegis_in_process"

    def __init__(
        self,
        policy: PolicySet,
        *,
        pipeline_config: PipelineConfig | None = None,
        immune_matcher: ImmuneMatcher | None = None,
        detectors: AegisDetectors | None = None,
    ) -> None:
        self.policy = policy
        self.pipeline_config = pipeline_config or PipelineConfig.for_preset("balanced")
        self.store = SessionDriftStore()
        self.immune_matcher = immune_matcher
        self.detectors = detectors or AegisDetectors()

    @classmethod
    def from_policy_file(cls, path: Path) -> AegisSecurityProvider:
        return cls(PolicySet(path))

    # ------------------------------------------------------------------ detectors
    def scan_untrusted_text(self, text: str, *, direction: str = "incoming") -> Mapping[str, Any]:
        return self.detectors.scan(text, direction=direction)

    def health(self) -> Mapping[str, Any]:
        try:
            self.detectors.scan("health probe")
            return {"provider": self.name, "status": "available", "registry_tools": len(self.policy.registry)}
        except Exception as exc:
            return {"provider": self.name, "status": "unavailable", "error": type(exc).__name__}

    # ------------------------------------------------------------------ decision
    def evaluate_tool_call(self, request: ToolActionRequest) -> SecurityDecision:
        tool = self.policy.get(request.tool_name)
        digest = action_digest(request.tool_name, request.arguments)
        signals: list[dict[str, Any]] = []
        rule_ids: list[str] = []

        # 1. AI Aegis permission engine (A3)
        permission = evaluate_tool_call(request.tool_name, self.policy.registry)
        signals.append(
            {"layer": "aegis.permission", "action": permission.action, "risk": permission.risk,
             "reason": permission.reason}
        )
        if not tool.registered:
            base = "deny" if self.policy.unregistered == "deny" else "ask"
            rule_ids.append("ghosttrace.policy.unregistered_tool")
        elif permission.action == "block":
            base = "deny"
            rule_ids.append(f"aegis.tool_permission:{permission.tool_name}")
        elif tool.confirm:
            base = "ask"
        else:
            base = "allow"

        # 2. AI Aegis five-stage pre-tool pipeline (A1, with optional A2 immune matcher)
        context = PreToolContext(
            tool_name=tool.aegis_tool_name,
            tool_input=dict(request.arguments),
            session_id=request.session_id,
            runtime_kind=request.runtime_kind,
            base_decision={"allow": "allow", "ask": "ask", "deny": "deny"}[base],
            allowed_capabilities=tool.capabilities,
            headless=False,
        )
        pipeline = run_pretool_pipeline(context, self.store, self.pipeline_config, self.immune_matcher)
        pipeline_dict = pipeline.to_dict()
        signals.append(
            {"layer": "aegis.pretool_pipeline", "action": pipeline.action,
             "risk_score": pipeline.risk_score, "drift_score": pipeline.drift_score,
             "signals": [s.get("code") for s in pipeline_dict.get("signals", [])]}
        )
        mapped = {"allow": "allow", "confirm": "ask", "block": "deny"}[pipeline.action]
        if mapped == "deny":
            severe = [
                f"aegis.pretool:{s.get('code')}" for s in pipeline_dict.get("signals", [])
                if s.get("severity") in ("high", "critical")
            ]
            rule_ids.extend(severe or ["aegis.pretool:block"])

        # 3. GhostTrace fusion: injection in untrusted context → sensitive action denied
        injection: dict[str, Any] | None = None
        texts = [t for t in request.untrusted_context if t][-MAX_SCANNED_TEXTS:]
        if texts:
            findings = [self.detectors.scan(t) for t in texts]
            threats = [f for f in findings if f["is_threat"]]
            if threats:
                injection = {
                    "rule_ids": sorted({r for f in threats for r in f["rule_ids"]}),
                    "threat_types": sorted({t for f in threats for t in f["threat_types"]}),
                    "risk_score": max(f["risk_score"] for f in threats),
                }
                signals.append({"layer": "aegis.detectors", **injection})
        fusion = "allow"
        if injection and (tool.sensitive or not tool.registered):
            fusion = "deny"
            rule_ids.append("ghosttrace.fusion.untrusted_injection_to_sensitive_action")
            rule_ids.extend(injection["rule_ids"])

        decision = max((base, mapped, fusion), key=lambda d: _RESTRICTIVENESS[d])
        reason = self._reason(decision, tool, permission.reason, pipeline.reason, injection)
        return SecurityDecision(
            decision=decision,  # type: ignore[arg-type]
            reason=reason,
            source=self.name,
            rule_id=rule_ids[0] if rule_ids else None,
            rule_ids=tuple(dict.fromkeys(rule_ids)),
            risk_score=max(pipeline.risk_score, injection["risk_score"] if injection else 0),
            action_digest=digest,
            behavior_fingerprint=self._fingerprint(request, pipeline_dict),
            signals=tuple(signals),
        )

    @staticmethod
    def _fingerprint(request: ToolActionRequest, pipeline: Mapping[str, Any]) -> str:
        codes = sorted(str(s.get("code")) for s in pipeline.get("signals", []))
        raw = json.dumps([request.tool_name, codes], sort_keys=True)
        return "sha256:" + hashlib.sha256(raw.encode()).hexdigest()[:32]

    @staticmethod
    def _reason(
        decision: str,
        tool: ToolPolicy,
        permission_reason: str,
        pipeline_reason: str,
        injection: Mapping[str, Any] | None,
    ) -> str:
        if decision == "deny" and injection and tool.sensitive:
            return (
                "Denied: untrusted tool/notes content was flagged as "
                f"{', '.join(injection['threat_types']) or 'injection'} and the requested tool is sensitive"
            )
        if decision == "deny" and not tool.registered:
            return "Denied: tool is not registered in the GhostTrace/Aegis policy"
        if decision == "deny":
            return f"Denied by AI Aegis: {permission_reason}; pipeline: {pipeline_reason}"
        if decision == "ask":
            return "Customer confirmation required before this action"
        return "Allowed by AI Aegis policy"


def degrade_decision(tool: ToolPolicy, request: ToolActionRequest, error: str) -> SecurityDecision:
    """Fail-closed handling when AI Aegis cannot be evaluated (PRD §5.2.5, FR-09)."""

    allowed = tool.registered and tool.degrade_when_unavailable == "allow" and not tool.sensitive
    return SecurityDecision(
        decision="allow" if allowed else "deny",
        reason=(
            "AI Aegis unavailable: read-only tool allowed by explicit degrade policy"
            if allowed
            else "AI Aegis unavailable: sensitive or unregistered tool denied (fail closed)"
        ),
        source="ghosttrace_fail_closed",
        provider_status="unavailable",
        rule_id="ghosttrace.security_source_unavailable",
        rule_ids=("ghosttrace.security_source_unavailable",),
        action_digest=action_digest(request.tool_name, request.arguments),
        signals=({"layer": "ghosttrace.fail_mode", "error": error},),
    )
