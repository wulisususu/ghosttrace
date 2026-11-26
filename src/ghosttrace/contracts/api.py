# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Public API response/request models (the frontend types are generated from these)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T")


class Page(BaseModel, Generic[T]):  # noqa: UP046 (pydantic generic model)
    items: list[T]
    next_cursor: str | None = None


class Provenanced(BaseModel):
    """Every displayed state says where it came from and whether it was a real run."""

    model_config = ConfigDict(from_attributes=True)


class TargetIn(BaseModel):
    name: str = Field(min_length=2, max_length=128, pattern=r"^[a-z0-9][a-z0-9\-]*$")
    kind: Literal["langgraph", "generic_otel"]
    environment: Literal["lab", "production"]
    code_ref: str = Field(min_length=1, max_length=1024)
    allowed_paths: list[str] = Field(default_factory=list, max_length=50)
    endpoints: dict[str, str] = Field(default_factory=dict)
    lab_repo_path: str | None = None


class TargetOut(Provenanced):
    id: uuid.UUID
    project_id: str
    name: str
    kind: str
    environment: str
    code_ref: str
    allowed_paths: list[str]
    endpoints: dict[str, Any]
    lab_repo_path: str | None
    created_at: datetime
    updated_at: datetime


class SourceOut(BaseModel):
    source_type: str
    source_instance: str
    state: str  # PRD vocabulary: connected/degraded/stale/disconnected/unsupported
    raw_state: str
    last_success_at: datetime | None
    error_code: str | None
    error_summary: str | None
    received_count: int
    dropped_count: int
    unresolved_count: int
    data_gaps: list[dict[str, Any]]
    updated_at: datetime


class IntegrationStatus(BaseModel):
    name: str
    status: Literal["connected", "degraded", "stale", "disconnected", "not_configured", "unsupported"]
    detail: dict[str, Any] = Field(default_factory=dict)


class TaskOut(Provenanced):
    task_id: str
    trace_id: str | None
    status: str
    service_instance: str | None
    started_at: datetime
    ended_at: datetime | None
    duration_ms: int | None
    error_class: str | None
    provenance: str


class SpanOut(BaseModel):
    span_id: str
    parent_span_id: str | None
    service: str | None
    name: str
    kind: str | None
    started_at: datetime | None
    ended_at: datetime
    duration_ms: int | None
    status: str | None
    http_status: int | None
    tool_name: str | None
    error_class: str | None
    event_id: uuid.UUID
    source_type: str
    exceptions: list[dict[str, Any]] = Field(default_factory=list)


class TraceOut(BaseModel):
    trace_id: str
    task: TaskOut | None
    spans: list[SpanOut]
    events: list[dict[str, Any]]


class IncidentSummary(Provenanced):
    id: uuid.UUID
    title: str | None
    severity: str
    state: str
    workflow_status: str
    category: str | None
    first_seen: datetime
    last_seen: datetime
    resolved_at: datetime | None = None  # incident state (recovery gate), not the workflow
    alert_count: int
    reopen_count: int
    trace_id: str | None
    task_id: str | None
    target_id: uuid.UUID | None
    row_version: int
    data_reliability: dict[str, Any] = Field(default_factory=dict)
    # Derived from the category, not stored: a security event (blocked tool call) vs a business fault.
    kind: Literal["business", "security"] = "business"


class EvidenceOut(BaseModel):
    id: uuid.UUID
    kind: str
    claim: str | None
    source_ref: str
    summary: dict[str, Any]
    location: dict[str, Any] | None
    provenance: str
    source_type: str
    range_start: datetime
    range_end: datetime
    source_expired: bool


class TimelineItem(BaseModel):
    at: datetime
    kind: str
    title: str
    source: str
    source_type: str | None = None
    ref: str | None = None
    detail: dict[str, Any] = Field(default_factory=dict)


class IncidentDetail(IncidentSummary):
    symptom_resource: dict[str, Any] | None = None
    alerts: list[dict[str, Any]] = Field(default_factory=list)
    transitions: list[dict[str, Any]] = Field(default_factory=list)
    latest_diagnosis_id: uuid.UUID | None = None
    # Derived, not stored (spec incident-workflow-reconciliation): how the alerts' recovery is evidenced
    # (business / health_check_legacy / mixed / other / open / none) and whose change it followed
    # (own_patch / other_run / natural / mixed).
    recovery: dict[str, Any] = Field(default_factory=dict)


class IncidentEvidenceOut(BaseModel):
    incident_id: uuid.UUID
    diagnosis_revision: int | None
    supporting: list[EvidenceOut]
    contradicting: list[EvidenceOut]
    missing: list[str]
    related_events: list[dict[str, Any]]


class TransitionIn(BaseModel):
    to_status: Literal["investigating", "cancelled", "insufficient_evidence", "blocked"]
    reason: str = Field(min_length=3, max_length=2000)
    expected_version: int


class AcknowledgeIn(BaseModel):
    expected_version: int


class SecurityReviewIn(BaseModel):
    """A person records that a blocked dangerous tool call stayed blocked (spec historical-alert-reconciliation)."""

    expected_version: int
    note: str = Field(min_length=3, max_length=1000)


class SeverityIn(BaseModel):
    severity: Literal["P1", "P2", "P3"]
    reason: str = Field(min_length=3, max_length=1000)
    expected_version: int


class SecurityEventOut(Provenanced):
    id: uuid.UUID
    source: str
    provider_status: str
    rule_id: str | None
    rule_ids: list[str]
    tool_name: str
    action_digest: str
    decision: str
    executed: bool
    risk_score: int | None
    reason: str | None
    trace_id: str | None
    task_id: str | None
    created_at: datetime


class AuditOut(Provenanced):
    seq: int
    actor_id: str
    action: str
    entity_type: str
    entity_id: str
    decision: str | None
    details: dict[str, Any]
    created_at: datetime
    row_hash: str


class AuditIntegrityOut(BaseModel):
    ok: bool
    total: int
    chain_origin_seq: int | None
    tampered_at: int | None
    reason: str | None
    last_verified_at: str
    scope: str | None = None


class JobOut(Provenanced):
    id: uuid.UUID
    kind: str
    executor: str
    status: str
    attempts: int
    max_attempts: int
    owner_id: str
    runner_id: uuid.UUID | None
    result: dict[str, Any] | None
    error: dict[str, Any] | None
    cancel_requested: bool
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class JobAccepted(BaseModel):
    job_id: uuid.UUID
    status: str
    resource_id: uuid.UUID | None = None
