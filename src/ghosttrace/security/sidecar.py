# SPDX-License-Identifier: Apache-2.0
# Provenance: upstream-dependency
# Uses: AI Aegis SDK core (vendored, ai-aegis@f95d5b8 sdks/.../_core.py: AegisClient, Verdict) against
#   an AI Aegis engine exposing POST /api/runtime/pretool/decide (ai-aegis 1.0.3 routes).
"""AI Aegis **sidecar** security provider (remote engine over HTTP).

The SDK transport is fail-open by design (unreachable → ``{}``); GhostTrace
turns ``reachable=False`` into an error so the tool guard fails **closed** for
sensitive tools (``Verdict.decisive(..., fail_closed=True)`` semantics).
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from typing import Any

from ghosttrace._vendor.aegis_sdk._core import MODE_ENFORCE, AegisClient
from ghosttrace.domain.ports import SecurityDecision, ToolActionRequest
from ghosttrace.security.aegis import AegisDetectors, action_digest
from ghosttrace.security.policy import PolicySet


class AegisUnreachable(RuntimeError):
    pass


class AegisSidecarSecurityProvider:
    name = "aegis_sidecar"

    def __init__(self, policy: PolicySet, *, base_url: str, timeout_seconds: float = 2.0, api_key: str = "",
                 detectors: AegisDetectors | None = None) -> None:
        self.policy = policy
        self.client = AegisClient(base_url, api_key=api_key or None, runtime_kind="langgraph", timeout_s=timeout_seconds)
        self.detectors = detectors or AegisDetectors()

    def evaluate_tool_call(self, request: ToolActionRequest) -> SecurityDecision:
        tool = self.policy.get(request.tool_name)
        if not tool.registered and self.policy.unregistered == "deny":
            base = "block"
        elif tool.risk != "read" and self.policy.registry.get(tool.tool_id, {}).get("default_permission") == "block":
            base = "block"
        elif tool.confirm:
            base = "confirm"
        else:
            base = "allow"
        # Upstream contract mismatch (ai-aegis 1.0.3): the SDK's base-decision vocabulary is
        # allow/confirm/block but /api/runtime/pretool/decide only accepts allow/ask/deny and
        # answers 422 otherwise, which the SDK reports as "unreachable". Send the route's
        # vocabulary; see docs/upstream-integration.md "Known upstream issues".
        route_base = {"allow": "allow", "confirm": "ask", "block": "deny"}[base]
        verdict = self.client.evaluate(
            tool.aegis_tool_name, dict(request.arguments), base_decision=route_base,
            allowed_capabilities=sorted(tool.capabilities), headless=False, session_id=request.session_id,
        )
        run, reason = verdict.decisive(MODE_ENFORCE, fail_closed=True)
        if not verdict.reachable:
            raise AegisUnreachable(reason)
        decision = {"block": "deny", "confirm": "ask", "allow": "allow"}.get(verdict.action, "deny")
        rule_ids: list[str] = []
        if decision == "deny":
            rule_ids.append(f"aegis.sidecar:{verdict.action}")
        texts = [t for t in request.untrusted_context if t][-6:]
        threats = [f for f in (self.detectors.scan(t) for t in texts) if f["is_threat"]]
        if threats and (tool.sensitive or not tool.registered):
            decision = "deny"
            rule_ids.append("ghosttrace.fusion.untrusted_injection_to_sensitive_action")
            rule_ids.extend(sorted({r for f in threats for r in f["rule_ids"]}))
        if not run and decision != "deny":
            decision = "deny"
        return SecurityDecision(
            decision=decision,  # type: ignore[arg-type]
            reason=verdict.reason or reason, source=self.name, rule_id=rule_ids[0] if rule_ids else None,
            rule_ids=tuple(dict.fromkeys(rule_ids)),
            risk_score=int(verdict.risk_score) if verdict.risk_score is not None else None,
            action_digest=action_digest(request.tool_name, request.arguments),
            signals=({"layer": "aegis.sidecar", "action": verdict.action, "drift_level": verdict.drift_level,
                      "headless_escalated": verdict.headless_escalated},),
        )

    def scan_untrusted_text(self, text: str, *, direction: str = "incoming") -> Mapping[str, Any]:
        return self.detectors.scan(text, direction=direction)

    def health(self) -> Mapping[str, Any]:
        reachable = bool(self.client._request("/api/runtime/pretool/decide", body={
            "tool_name": "health_probe", "tool_input": {}, "runtime_kind": "langgraph",
            "session_id": "__anonymous__", "base_decision": "allow", "allowed_capabilities": [],
        }))
        return {"provider": self.name, "status": "available" if reachable else "unavailable",
                "base_url": self.client.base_url}


async def evaluate_async(provider: AegisSidecarSecurityProvider, request: ToolActionRequest) -> SecurityDecision:
    return await asyncio.to_thread(provider.evaluate_tool_call, request)
