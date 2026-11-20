# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Ports: every external capability GhostTrace uses sits behind one of these.

Business services depend on these protocols only; concrete adapters (AI Aegis,
LayerTrace, OpenAI-compatible models, the remote Docker runner, …) are wired
in ``ghosttrace.wiring``. Tests may substitute fakes that are clearly marked
as simulated.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal, Protocol, runtime_checkable

# --------------------------------------------------------------------------- security

SecurityDecisionKind = Literal["allow", "deny", "ask", "error"]
TrustLevel = Literal["trusted", "user", "untrusted"]


@dataclass(frozen=True)
class ToolActionRequest:
    """A tool call about to execute at the agent's tool boundary (FR-09)."""

    tool_name: str
    arguments: Mapping[str, Any]
    session_id: str
    actor_id: str
    runtime_kind: str = "langgraph"
    project_id: str = "prj_demo"
    target_id: str | None = None
    task_id: str | None = None
    trace_id: str | None = None
    span_id: str | None = None
    # Untrusted texts that influenced this call (tool results, notes) for injection scans.
    untrusted_context: Sequence[str] = ()
    trust_level: TrustLevel = "user"
    headless: bool = True


@dataclass(frozen=True)
class SecurityDecision:
    decision: SecurityDecisionKind
    reason: str
    source: str
    provider_status: Literal["available", "unavailable", "degraded"] = "available"
    rule_id: str | None = None
    rule_ids: tuple[str, ...] = ()
    risk_score: int | None = None
    action_digest: str = ""
    behavior_fingerprint: str | None = None
    signals: tuple[Mapping[str, Any], ...] = ()

    @property
    def allowed(self) -> bool:
        return self.decision == "allow"


@runtime_checkable
class SecurityProvider(Protocol):
    name: str

    def evaluate_tool_call(self, request: ToolActionRequest) -> SecurityDecision: ...

    def scan_untrusted_text(self, text: str, *, direction: str = "incoming") -> Mapping[str, Any]: ...

    def health(self) -> Mapping[str, Any]: ...


# --------------------------------------------------------------------------- telemetry


@dataclass(frozen=True)
class NormalizedEvent:
    """Internal event contract (PRD §9.2) produced by every telemetry adapter."""

    event_id: str
    project_id: str
    type: str
    occurred_at: datetime
    observed_at: datetime
    source: str
    source_type: str
    service: str | None
    service_instance: str | None
    container_id: str | None
    trace_id: str | None
    span_id: str | None
    parent_span_id: str | None
    task_id: str | None
    severity: str
    attributes: Mapping[str, Any]
    resource_ref: Mapping[str, str] | None = None
    provenance: str = "observed"


@runtime_checkable
class TelemetryProvider(Protocol):
    """Turns a raw payload (OTLP, native batch, LayerTrace API) into normalized events."""

    name: str

    def normalize(self, payload: Any, *, project_id: str, received_at: datetime) -> list[NormalizedEvent]: ...


# --------------------------------------------------------------------------- incidents / diagnosis


@runtime_checkable
class IncidentRepository(Protocol):
    async def get(self, incident_id: uuid.UUID) -> Any: ...

    async def list(self, *, project_id: uuid.UUID, filters: Mapping[str, Any], limit: int, cursor: str | None) -> tuple[list[Any], str | None]: ...

    async def transition(
        self, incident_id: uuid.UUID, to_status: str, *, actor_id: str, reason: str,
        basis: Mapping[str, Any] | None = None, expected_version: int | None = None,
    ) -> Any: ...


@runtime_checkable
class DiagnosisEngine(Protocol):
    async def diagnose(self, incident_id: uuid.UUID, *, actor_id: str) -> Any: ...


# --------------------------------------------------------------------------- LLM


@dataclass(frozen=True)
class LLMMessage:
    role: Literal["system", "user", "assistant"]
    content: str


@dataclass(frozen=True)
class LLMResult:
    text: str
    model: str
    profile: str
    prompt_tokens: int
    completion_tokens: int
    latency_ms: int
    cost_usd: float = 0.0
    raw_finish_reason: str | None = None
    # Reasoning models: tokens spent before the visible answer (if the provider reports
    # them) and whether reasoning text was returned. The reasoning text itself is never kept.
    reasoning_tokens: int | None = None
    reasoning_present: bool = False


class LLMUnavailable(RuntimeError):
    """No model configured, budget exhausted, or endpoint unreachable.

    ``reason`` is machine-readable (``no_profile``, ``budget_job_tokens``,
    ``budget_daily_cost``, ``budget_daily_tokens``, ``budget_daily_requests``,
    ``http_rejected``, ``malformed_response``, ``upstream_error``, ``timeout``);
    ``str(exc)`` stays the human message.
    """

    def __init__(self, message: str = "", *, reason: str = "unavailable", http_status: int | None = None) -> None:
        super().__init__(message)
        self.reason = reason
        self.http_status = http_status


class LLMTimeout(LLMUnavailable):
    """Every transport attempt timed out."""


@runtime_checkable
class LLMProvider(Protocol):
    def available(self, purpose: str) -> bool: ...

    async def complete(
        self, messages: Sequence[LLMMessage], *, purpose: str, max_tokens: int,
        response_format_json: bool = False, job_id: uuid.UUID | None = None,
    ) -> LLMResult: ...


# --------------------------------------------------------------------------- lab / runner

RunnerJobKind = Literal[
    "lab.inject_fault",
    "lab.restore_fault",
    "lab.health_check",
    "lab.apply_patch",
    "repro.run",
    "verify.run",
]


@dataclass(frozen=True)
class RunnerJobSpec:
    kind: RunnerJobKind
    params: Mapping[str, Any]
    target_id: str
    timeout_seconds: int
    required_capabilities: tuple[str, ...] = ()


@dataclass(frozen=True)
class RunnerJobResult:
    status: Literal["succeeded", "failed"]
    execution_mode: Literal["real", "simulated"]
    output: Mapping[str, Any]
    artifacts: Sequence[Mapping[str, Any]] = field(default_factory=tuple)
    error: Mapping[str, Any] | None = None


@runtime_checkable
class LabRunner(Protocol):
    """Dispatches typed jobs to a trusted runner (remote or fake)."""

    async def submit(self, spec: RunnerJobSpec, *, owner_id: str, project_id: str,
                     idempotency_key: str | None = None) -> uuid.UUID: ...

    async def status(self, job_id: uuid.UUID) -> Mapping[str, Any]: ...

    async def cancel(self, job_id: uuid.UUID, *, actor_id: str) -> None: ...


@runtime_checkable
class FaultInjector(Protocol):
    async def inject(self, *, target_id: uuid.UUID, scenario_id: str, actor_id: str,
                     ttl_seconds: int | None = None) -> Any: ...

    async def restore(self, experiment_id: uuid.UUID, *, actor_id: str) -> Any: ...


# --------------------------------------------------------------------------- repair


@runtime_checkable
class PatchGenerator(Protocol):
    async def generate(self, diagnosis_id: uuid.UUID, *, actor_id: str) -> Any: ...


@runtime_checkable
class PatchVerifier(Protocol):
    async def verify(self, patch_id: uuid.UUID, *, actor_id: str) -> Any: ...


@runtime_checkable
class ApprovalService(Protocol):
    async def decide(self, patch_id: uuid.UUID, *, actor_id: str, roles: frozenset[str],
                     decision: Literal["approved", "rejected"], comment: str | None,
                     expected_patch_digest: str) -> Any: ...

    async def consume(self, patch_id: uuid.UUID, *, job_id: uuid.UUID, baseline_sha: str) -> Any: ...
