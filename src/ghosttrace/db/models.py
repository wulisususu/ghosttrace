# SPDX-License-Identifier: Apache-2.0
# Provenance: upstream-adapted
# Upstream: LayerTrace@2c500731c4011d1a0d510856ae82956e54cec531:apps/control_plane/models/
#   (resource.py, relationship.py, event.py, incident.py, task.py, diagnosis.py, source.py,
#   scenario.py)
# Copyright (c) LayerTrace Project. Modifications Copyright (c) 2026 GhostTrace contributors.
# Changes: the LayerTrace tables keep their column names and constraints so the vendored
#   diagnosis / incident / inventory services run unchanged against them; JSONB/ARRAY are
#   replaced by portable types; GhostTrace columns (trace/span ids, source_type, workflow
#   status, row versions) are added.  Tables from ``Project`` downwards are GhostTrace
#   originals (PRD §9.1) except ``AuditEvent`` whose hash-chain columns follow AI Aegis
#   ``tool_call_audit`` (custom_tools.py, ai-aegis 1.0.3).
"""GhostTrace persistence model."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from ghosttrace.db.base import (
    PROVENANCE_CHECK,
    SOURCE_TYPE_CHECK,
    Base,
    CreatedAtMixin,
    JSONType,
    UpdatedAtMixin,
    UTCDateTime,
    UUIDList,
    UUIDPrimaryKey,
    utcnow,
)

# Relationship vocabulary (LayerTrace models/relationship.py) – GhostTrace topologies use
# host/container/service_instance/service/project.
RELATIONSHIP_TYPES = (
    "hosts",
    "contains",
    "runs",
    "instance_of",
    "depends_on",
    "attached_to",
    "backed_by",
    "belongs_to",
)
RESOURCE_KINDS = (
    "project",
    "host",
    "vm",
    "container",
    "service",
    "service_instance",
    "gpu",
    "vgpu",
)


def _in(column: str, values: tuple[str, ...]) -> str:
    return "{} IN ({})".format(column, ",".join(f"'{v}'" for v in values))


# =====================================================================
# LayerTrace-derived evidence / topology / incident tables
# =====================================================================


class Resource(UUIDPrimaryKey, Base):
    __tablename__ = "resources"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "provider", "provider_instance", "kind", "source_id",
            name="uq_resource_identity",
        ),
        CheckConstraint(_in("kind", RESOURCE_KINDS), name="resource_kind"),
        CheckConstraint(PROVENANCE_CHECK, name="resource_provenance"),
        CheckConstraint("first_seen <= last_seen", name="resource_seen_order"),
        Index("ix_resource_project_kind", "project_id", "kind"),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    kind: Mapped[str] = mapped_column(String(64), nullable=False)
    provider: Mapped[str] = mapped_column(String(64), nullable=False)
    provider_instance: Mapped[str] = mapped_column(String(128), nullable=False)
    source_id: Mapped[str] = mapped_column(String(512), nullable=False)
    display_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    attributes: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    provenance: Mapped[str] = mapped_column(String(16), nullable=False)
    first_seen: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    last_seen: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)


class ResourceAlias(UUIDPrimaryKey, Base):
    __tablename__ = "resource_aliases"
    __table_args__ = (
        Index(
            "uq_alias_active",
            "namespace",
            "external_id",
            unique=True,
            postgresql_where=text("valid_to IS NULL"),
            sqlite_where=text("valid_to IS NULL"),
        ),
        CheckConstraint("valid_to IS NULL OR valid_to > valid_from", name="alias_validity"),
        CheckConstraint(PROVENANCE_CHECK, name="alias_provenance"),
        Index("ix_alias_resource", "resource_id"),
    )

    resource_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("resources.id", ondelete="CASCADE"), nullable=False
    )
    namespace: Mapped[str] = mapped_column(String(128), nullable=False)
    external_id: Mapped[str] = mapped_column(String(512), nullable=False)
    valid_from: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    valid_to: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    provenance: Mapped[str] = mapped_column(String(16), nullable=False)
    confirmed_by: Mapped[str | None] = mapped_column(String(256), nullable=True)


class Relationship(UUIDPrimaryKey, Base):
    __tablename__ = "relationships"
    __table_args__ = (
        CheckConstraint("from_id <> to_id", name="relationship_no_self"),
        CheckConstraint("valid_to IS NULL OR valid_to > valid_from", name="relationship_validity"),
        CheckConstraint(_in("type", RELATIONSHIP_TYPES), name="relationship_type"),
        CheckConstraint(PROVENANCE_CHECK, name="relationship_provenance"),
        Index("ix_relationship_to", "to_id"),
        Index("ix_relationship_from", "from_id"),
        Index("ix_relationship_valid", "from_id", "type", "to_id"),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    from_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("resources.id", ondelete="CASCADE"), nullable=False
    )
    type: Mapped[str] = mapped_column(String(64), nullable=False)
    to_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("resources.id", ondelete="CASCADE"), nullable=False
    )
    valid_from: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    valid_to: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    source: Mapped[str] = mapped_column(String(256), nullable=False)
    provenance: Mapped[str] = mapped_column(String(16), nullable=False)
    confidence_note: Mapped[str | None] = mapped_column(Text, nullable=True)


class Event(UUIDPrimaryKey, Base):
    """Immutable structured fact (PRD "Observation").  Corrections are new events."""

    __tablename__ = "events"
    __table_args__ = (
        UniqueConstraint("project_id", "source", "event_id", name="uq_event_project_source_id"),
        CheckConstraint(_in("severity", ("info", "warning", "error", "critical")), name="event_severity"),
        CheckConstraint(
            _in("resolution_state", ("resolved", "unresolved", "rejected")),
            name="event_resolution_state",
        ),
        CheckConstraint(PROVENANCE_CHECK, name="event_provenance"),
        CheckConstraint(SOURCE_TYPE_CHECK, name="event_source_type"),
        CheckConstraint(
            "provenance <> 'replayed' OR (scenario_name IS NOT NULL AND scenario_offset IS NOT NULL)",
            name="event_replayed_scenario",
        ),
        Index("ix_event_resource_time", "tenant_id", "resource_id", "occurred_at"),
        Index("ix_event_resolution", "project_id", "resolution_state", "observed_at"),
        Index("ix_event_type_time", "project_id", "type", "occurred_at"),
        Index("ix_event_trace", "trace_id"),
        Index("ix_event_event_id", "event_id"),
    )

    event_id: Mapped[str] = mapped_column(String(256), nullable=False)
    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    target_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    resource_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("resources.id", ondelete="SET NULL"), nullable=True
    )
    resource_ref: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    type: Mapped[str] = mapped_column(String(128), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    observed_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    ingested_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default="info")
    payload: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    correlation: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    source: Mapped[str] = mapped_column(String(128), nullable=False)
    provenance: Mapped[str] = mapped_column(String(16), nullable=False)
    source_type: Mapped[str] = mapped_column(String(32), nullable=False, default="live_execution")
    raw_ref: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    resolution_state: Mapped[str] = mapped_column(String(16), nullable=False, default="resolved")
    scenario_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    scenario_offset: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # GhostTrace trace correlation
    trace_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    span_id: Mapped[str | None] = mapped_column(String(16), nullable=True)
    parent_span_id: Mapped[str | None] = mapped_column(String(16), nullable=True)
    service: Mapped[str | None] = mapped_column(String(128), nullable=True)
    payload_digest: Mapped[str | None] = mapped_column(String(80), nullable=True)
    redaction_version: Mapped[str] = mapped_column(String(16), nullable=False, default="v1")
    removed_keys: Mapped[list[Any]] = mapped_column(JSONType, nullable=False, default=list)


class Evidence(UUIDPrimaryKey, CreatedAtMixin, Base):
    __tablename__ = "evidence"
    __table_args__ = (
        CheckConstraint(PROVENANCE_CHECK, name="evidence_provenance"),
        CheckConstraint("range_start <= range_end", name="evidence_range"),
        Index("ix_evidence_resource", "resource_id", "range_start", "range_end"),
        Index("ix_evidence_kind", "project_id", "kind"),
        Index("ix_evidence_source_ref", "project_id", "source_ref"),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    kind: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("resources.id", ondelete="SET NULL"), nullable=True
    )
    range_start: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    range_end: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    source_ref: Mapped[str] = mapped_column(Text, nullable=False)
    summary: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    query_parameters: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    provenance: Mapped[str] = mapped_column(String(16), nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    source_expired: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    retention_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # GhostTrace citation fields
    claim: Mapped[str | None] = mapped_column(Text, nullable=True)
    location: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    checksum: Mapped[str | None] = mapped_column(String(80), nullable=True)
    source_type: Mapped[str] = mapped_column(String(32), nullable=False, default="live_execution")


class Alert(UUIDPrimaryKey, Base):
    __tablename__ = "alerts"
    __table_args__ = (
        CheckConstraint(_in("state", ("pending", "firing", "resolved")), name="alert_state"),
        CheckConstraint(_in("severity", ("info", "warning", "error", "critical")), name="alert_severity"),
        CheckConstraint(PROVENANCE_CHECK, name="alert_provenance"),
        UniqueConstraint("source", "source_alert_id", name="uq_alert_source"),
        Index("ix_alert_fingerprint", "project_id", "fingerprint", "state"),
        Index("ix_alert_resource", "resource_id", "starts_at"),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    rule_id: Mapped[str] = mapped_column(String(64), nullable=False)
    rule_version: Mapped[str] = mapped_column(String(32), nullable=False)
    fingerprint: Mapped[str] = mapped_column(String(256), nullable=False)
    resource_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("resources.id", ondelete="SET NULL"), nullable=True
    )
    state: Mapped[str] = mapped_column(String(16), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    starts_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    ends_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    source: Mapped[str] = mapped_column(String(128), nullable=False)
    source_alert_id: Mapped[str | None] = mapped_column(String(256), nullable=True)
    provenance: Mapped[str] = mapped_column(String(16), nullable=False)
    parent_alert_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("alerts.id", ondelete="SET NULL"), nullable=True
    )
    annotations: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)


INCIDENT_WORKFLOW_STATES = (
    "detected",
    "investigating",
    "reproduced",
    "patch_proposed",
    "verifying",
    "verified",
    "awaiting_approval",
    "resolved",
    "blocked",
    "failed",
    "cancelled",
    "insufficient_evidence",
    # Security incidents only (spec historical-alert-reconciliation): the dangerous action was blocked, proven not
    # executed, and reviewed by a person. Not a business recovery and not a fix.
    "contained",
)


class Incident(UUIDPrimaryKey, Base):
    __tablename__ = "incidents"
    __table_args__ = (
        UniqueConstraint("project_id", "fingerprint", name="uq_incident_fingerprint"),
        CheckConstraint(_in("state", ("open", "acknowledged", "resolved")), name="incident_state"),
        CheckConstraint(_in("severity", ("P1", "P2", "P3")), name="incident_severity"),
        CheckConstraint(_in("workflow_status", INCIDENT_WORKFLOW_STATES), name="incident_workflow"),
        CheckConstraint("alert_count >= 1", name="incident_alert_count"),
        CheckConstraint("reopen_count >= 0", name="incident_reopen_count"),
        CheckConstraint("first_seen <= last_seen", name="incident_seen_order"),
        Index("ix_incident_state", "project_id", "state", "severity", "last_seen"),
        Index("ix_incident_workflow", "project_id", "workflow_status", "last_seen"),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    fingerprint: Mapped[str] = mapped_column(String(256), nullable=False)
    state: Mapped[str] = mapped_column(String(16), nullable=False, default="open")
    severity: Mapped[str] = mapped_column(String(4), nullable=False)
    first_seen: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    last_seen: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    alert_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    acknowledged_by: Mapped[str | None] = mapped_column(String(256), nullable=True)
    acknowledged_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    reopen_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    notification_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    title: Mapped[str | None] = mapped_column(Text, nullable=True)
    # GhostTrace workflow (PRD FR-03) on top of the LayerTrace lifecycle
    target_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    workflow_status: Mapped[str] = mapped_column(String(32), nullable=False, default="detected")
    category: Mapped[str | None] = mapped_column(String(64), nullable=True)
    task_id: Mapped[str | None] = mapped_column(String(256), nullable=True)
    trace_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=utcnow, onupdate=utcnow
    )


class IncidentTransition(UUIDPrimaryKey, CreatedAtMixin, Base):
    """Append-only history of workflow status changes (who / when / why)."""

    __tablename__ = "incident_transitions"
    __table_args__ = (Index("ix_incident_transition", "incident_id", "created_at"),)

    incident_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False
    )
    from_status: Mapped[str] = mapped_column(String(32), nullable=False)
    to_status: Mapped[str] = mapped_column(String(32), nullable=False)
    actor_id: Mapped[str] = mapped_column(String(256), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    basis: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)


class Silence(UUIDPrimaryKey, CreatedAtMixin, Base):
    __tablename__ = "silences"
    __table_args__ = (CheckConstraint("ends_at > starts_at", name="silence_window"),)

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    matcher: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    created_by: Mapped[str] = mapped_column(String(256), nullable=False)
    starts_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    ends_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)


class TaskRun(UUIDPrimaryKey, Base):
    __tablename__ = "task_runs"
    __table_args__ = (
        UniqueConstraint("project_id", "task_id", name="uq_task_run_project_task"),
        CheckConstraint(
            _in("status", ("running", "succeeded", "failed", "timed_out", "interrupted")),
            name="task_run_status",
        ),
        CheckConstraint(
            PROVENANCE_CHECK.replace("provenance IN", "status_provenance IN"),
            name="task_run_provenance",
        ),
        CheckConstraint("duration_ms IS NULL OR duration_ms >= 0", name="task_run_duration"),
        CheckConstraint("ended_at IS NULL OR ended_at >= started_at", name="task_run_time_order"),
        Index("ix_task_run_instance_time", "service_instance_id", "started_at"),
        Index("ix_task_run_status", "project_id", "status", "started_at"),
        Index("ix_task_run_trace", "trace_id"),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    target_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    task_id: Mapped[str] = mapped_column(String(256), nullable=False)
    service_instance_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("resources.id", ondelete="CASCADE"), nullable=False
    )
    trace_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    started_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="running")
    error_class: Mapped[str | None] = mapped_column(String(128), nullable=True)
    status_provenance: Mapped[str] = mapped_column(String(16), nullable=False)
    trigger_event_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("events.id", ondelete="SET NULL"), nullable=True
    )
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    model_duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tool_duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)

    @property
    def provenance(self) -> str:  # LayerTrace serialisers read ``provenance``
        return self.status_provenance


class ResourceSnapshot(UUIDPrimaryKey, Base):
    __tablename__ = "resource_snapshots"
    __table_args__ = (
        CheckConstraint(PROVENANCE_CHECK, name="snapshot_provenance"),
        Index("ix_snapshot_resource_time", "resource_id", "captured_at"),
    )

    resource_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("resources.id", ondelete="CASCADE"), nullable=False
    )
    captured_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    limits: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    image_digest: Mapped[str | None] = mapped_column(String(256), nullable=True)
    config_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    provenance: Mapped[str] = mapped_column(String(16), nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)


class Diagnosis(UUIDPrimaryKey, CreatedAtMixin, Base):
    __tablename__ = "diagnoses"
    __table_args__ = (
        UniqueConstraint("incident_id", "revision", name="uq_diagnosis_revision"),
        CheckConstraint("revision >= 1", name="diagnosis_revision"),
        CheckConstraint(
            _in("time_confidence", ("trusted", "degraded", "unknown")), name="diagnosis_time_confidence"
        ),
        CheckConstraint("window_start <= window_end", name="diagnosis_window"),
        CheckConstraint(
            _in("assessment", ("supported", "partial", "insufficient_evidence", "contradicted")),
            name="diagnosis_assessment",
        ),
        Index("ix_diagnosis_incident", "incident_id", "revision"),
    )

    incident_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    symptom_resource_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("resources.id", ondelete="SET NULL"), nullable=True
    )
    window_start: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    window_end: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    candidates: Mapped[list[Any]] = mapped_column(JSONType, nullable=False, default=list)
    supporting_evidence_ids: Mapped[list[uuid.UUID]] = mapped_column(
        UUIDList(), nullable=False, default=list
    )
    contradicting_evidence_ids: Mapped[list[uuid.UUID]] = mapped_column(
        UUIDList(), nullable=False, default=list
    )
    missing_evidence: Mapped[list[Any]] = mapped_column(JSONType, nullable=False, default=list)
    observed_impact: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    potential_impact: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    rule_versions: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    time_confidence: Mapped[str] = mapped_column(String(16), nullable=False)
    context_truncated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    input_signature: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # GhostTrace structured RCA (PRD FR-04 / §9.3)
    assessment: Mapped[str] = mapped_column(String(32), nullable=False, default="insufficient_evidence")
    category: Mapped[str | None] = mapped_column(String(64), nullable=True)
    generated_by: Mapped[str] = mapped_column(String(32), nullable=False, default="rules_only")
    hypotheses: Mapped[list[Any]] = mapped_column(JSONType, nullable=False, default=list)
    llm: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="ready")


class SourceStatus(UUIDPrimaryKey, UpdatedAtMixin, Base):
    __tablename__ = "source_statuses"
    __table_args__ = (
        UniqueConstraint("source_type", "source_instance", name="uq_source_status_identity"),
        CheckConstraint(
            _in(
                "state",
                ("not_configured", "healthy", "degraded", "stale", "unavailable", "permission_denied"),
            ),
            name="source_status_state",
        ),
        CheckConstraint("dropped_count >= 0", name="source_status_dropped"),
    )

    source_type: Mapped[str] = mapped_column(String(64), nullable=False)
    source_instance: Mapped[str] = mapped_column(String(128), nullable=False)
    state: Mapped[str] = mapped_column(String(32), nullable=False)
    last_success_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    missing_permissions: Mapped[list[Any]] = mapped_column(JSONType, nullable=False, default=list)
    capabilities: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    unresolved_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    queue_lag_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    dropped_count: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    data_gaps: Mapped[list[Any]] = mapped_column(JSONType, nullable=False, default=list)
    # GhostTrace scoping
    project_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    target_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    interval_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    received_count: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)


# =====================================================================
# GhostTrace originals (PRD §9.1)
# =====================================================================


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    uuid: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False, unique=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    owner_id: Mapped[str] = mapped_column(String(256), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)


class Target(UUIDPrimaryKey, CreatedAtMixin, UpdatedAtMixin, Base):
    __tablename__ = "targets"
    __table_args__ = (
        UniqueConstraint("project_id", "name", name="uq_target_project_name"),
        CheckConstraint(_in("kind", ("langgraph", "generic_otel")), name="target_kind"),
        CheckConstraint(_in("environment", ("lab", "production")), name="target_environment"),
    )

    project_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    environment: Mapped[str] = mapped_column(String(16), nullable=False)
    code_ref: Mapped[str] = mapped_column(Text, nullable=False)
    allowed_paths: Mapped[list[Any]] = mapped_column(JSONType, nullable=False, default=list)
    endpoints: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    otlp: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    lab_repo_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    repair_scope: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)


class FaultSample(UUIDPrimaryKey, CreatedAtMixin, Base):
    """A captured failing input (from a real trace) reusable by reproductions."""

    __tablename__ = "fault_samples"
    __table_args__ = (
        CheckConstraint(SOURCE_TYPE_CHECK, name="fault_sample_source_type"),
        Index("ix_fault_sample_incident", "incident_id"),
    )

    incident_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("incidents.id", ondelete="SET NULL"), nullable=True
    )
    target_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("targets.id"), nullable=False)
    scenario_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    trace_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    input_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    snapshot_digest: Mapped[str] = mapped_column(String(80), nullable=False)
    failure_signature: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    source_type: Mapped[str] = mapped_column(String(32), nullable=False)
    created_by: Mapped[str] = mapped_column(String(256), nullable=False)


class Reproduction(UUIDPrimaryKey, CreatedAtMixin, Base):
    __tablename__ = "reproductions"
    __table_args__ = (
        CheckConstraint(
            _in("mode", ("live_execution", "recorded_response_replay", "synthetic_fixture")),
            name="reproduction_mode",
        ),
        CheckConstraint(_in("execution_mode", ("real", "simulated")), name="reproduction_exec_mode"),
        Index("ix_reproduction_incident", "incident_id", "created_at"),
    )

    incident_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False
    )
    diagnosis_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("diagnoses.id", ondelete="SET NULL"), nullable=True
    )
    fault_sample_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("fault_samples.id", ondelete="SET NULL"), nullable=True
    )
    manifest: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    manifest_digest: Mapped[str] = mapped_column(String(80), nullable=False)
    mode: Mapped[str] = mapped_column(String(32), nullable=False)
    execution_mode: Mapped[str] = mapped_column(String(16), nullable=False)
    source_commit: Mapped[str] = mapped_column(String(64), nullable=False)
    environment_digest: Mapped[str | None] = mapped_column(String(80), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued")
    result: Mapped[str] = mapped_column(String(16), nullable=False, default="NOT_RUN")
    runs: Mapped[list[Any]] = mapped_column(JSONType, nullable=False, default=list)
    steps: Mapped[list[Any]] = mapped_column(JSONType, nullable=False, default=list)
    job_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    created_by: Mapped[str] = mapped_column(String(256), nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)


PATCH_STATUSES = (
    "draft",
    "proposed",
    "rejected",
    "approved_for_lab",
    "applied_to_lab",
    "failed",
    "superseded",
)


class PatchCandidate(UUIDPrimaryKey, CreatedAtMixin, UpdatedAtMixin, Base):
    __tablename__ = "patch_candidates"
    __table_args__ = (
        CheckConstraint(_in("status", PATCH_STATUSES), name="patch_status"),
        UniqueConstraint("diagnosis_id", "version", name="uq_patch_diagnosis_version"),
        Index("ix_patch_incident", "incident_id", "created_at"),
    )

    diagnosis_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("diagnoses.id", ondelete="CASCADE"), nullable=False
    )
    incident_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False
    )
    target_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("targets.id"), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    parent_patch_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    source_commit: Mapped[str] = mapped_column(String(64), nullable=False)
    diff_digest: Mapped[str] = mapped_column(String(80), nullable=False)
    diff_text: Mapped[str] = mapped_column(Text, nullable=False)
    files: Mapped[list[Any]] = mapped_column(JSONType, nullable=False, default=list)
    stats: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    risk: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    risk_level: Mapped[str] = mapped_column(String(16), nullable=False, default="unknown")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="draft")
    model_provenance: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    prompt_version: Mapped[str] = mapped_column(String(32), nullable=False)
    rationale: Mapped[str | None] = mapped_column(Text, nullable=True)
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


VERIFICATION_RESULTS = ("PASSED", "FAILED", "BLOCKED", "NOT_RUN", "INCONCLUSIVE", "FLAKY")


class VerificationRun(UUIDPrimaryKey, CreatedAtMixin, Base):
    __tablename__ = "verification_runs"
    __table_args__ = (
        CheckConstraint(_in("result", VERIFICATION_RESULTS), name="verification_result"),
        CheckConstraint(_in("execution_mode", ("real", "simulated")), name="verification_exec_mode"),
        CheckConstraint(
            "verified = false OR (result = 'PASSED' AND execution_mode = 'real')",
            name="verification_verified_requires_real_pass",
        ),
        Index("ix_verification_patch", "patch_id", "created_at"),
    )

    patch_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("patch_candidates.id", ondelete="CASCADE"), nullable=False
    )
    reproduction_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("reproductions.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued")
    result: Mapped[str] = mapped_column(String(16), nullable=False, default="NOT_RUN")
    execution_mode: Mapped[str] = mapped_column(String(16), nullable=False)
    verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    before: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    after: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    regressions: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    side_effects: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    report: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    environment_digest: Mapped[str | None] = mapped_column(String(80), nullable=True)
    job_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    reasons: Mapped[list[Any]] = mapped_column(JSONType, nullable=False, default=list)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    ended_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)


class SecurityEvent(UUIDPrimaryKey, CreatedAtMixin, Base):
    __tablename__ = "security_events"
    __table_args__ = (
        CheckConstraint(_in("decision", ("allow", "deny", "ask", "error")), name="security_decision"),
        Index("ix_security_event_trace", "trace_id"),
        Index("ix_security_event_time", "project_id", "created_at"),
    )

    project_id: Mapped[str] = mapped_column(String(64), nullable=False)
    target_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    provider_status: Mapped[str] = mapped_column(String(32), nullable=False, default="available")
    rule_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    rule_ids: Mapped[list[Any]] = mapped_column(JSONType, nullable=False, default=list)
    tool_name: Mapped[str] = mapped_column(String(256), nullable=False)
    action_digest: Mapped[str] = mapped_column(String(80), nullable=False)
    behavior_fingerprint: Mapped[str | None] = mapped_column(String(80), nullable=True)
    decision: Mapped[str] = mapped_column(String(16), nullable=False)
    executed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    risk_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    signals: Mapped[list[Any]] = mapped_column(JSONType, nullable=False, default=list)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    trust_level: Mapped[str | None] = mapped_column(String(32), nullable=True)
    trace_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    task_id: Mapped[str | None] = mapped_column(String(256), nullable=True)
    span_id: Mapped[str | None] = mapped_column(String(16), nullable=True)
    session_id: Mapped[str | None] = mapped_column(String(256), nullable=True)
    actor_id: Mapped[str | None] = mapped_column(String(256), nullable=True)


class Approval(UUIDPrimaryKey, CreatedAtMixin, Base):
    __tablename__ = "approvals"
    __table_args__ = (
        CheckConstraint(_in("decision", ("approved", "rejected")), name="approval_decision"),
        CheckConstraint(
            _in("status", ("active", "consumed", "expired", "revoked", "rejected", "cancelled")),
            name="approval_status",
        ),
        CheckConstraint(_in("scope", ("apply_to_lab",)), name="approval_scope"),
        Index(
            "uq_approval_one_active_per_patch",
            "patch_id",
            unique=True,
            postgresql_where=text("status = 'active'"),
            sqlite_where=text("status = 'active'"),
        ),
    )

    patch_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("patch_candidates.id", ondelete="CASCADE"), nullable=False
    )
    target_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("targets.id"), nullable=False)
    verification_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    actor_id: Mapped[str] = mapped_column(String(256), nullable=False)
    decision: Mapped[str] = mapped_column(String(16), nullable=False)
    scope: Mapped[str] = mapped_column(String(32), nullable=False)
    baseline_sha: Mapped[str] = mapped_column(String(64), nullable=False)
    patch_digest: Mapped[str] = mapped_column(String(80), nullable=False)
    patch_version: Mapped[int] = mapped_column(Integer, nullable=False)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    consumed_by_job: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)


LAB_APPLY_STATUSES = (
    "requested",
    "committed",
    "dispatched",
    # ADR-0014: acceptance after the runner deployed the patch, in this order. Only
    # business_recovered marks the patch applied_to_lab.
    "deployed",
    "health_verified",
    "business_recovered",
    "simulated",
    "rollback_pending",
    "rolled_back",
    "aborted",
    "needs_attention",
)


class LabApply(UUIDPrimaryKey, CreatedAtMixin, UpdatedAtMixin, Base):
    """Apply-to-lab saga (ADR-0013): one row per consumed approval, advanced step by step."""

    __tablename__ = "lab_applies"
    __table_args__ = (
        CheckConstraint(_in("status", LAB_APPLY_STATUSES), name="lab_apply_status"),
        UniqueConstraint("approval_id", name="uq_lab_apply_approval"),
        Index("ix_lab_apply_status", "status", "updated_at"),
        Index("ix_lab_apply_patch", "patch_id", "created_at"),
    )

    patch_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("patch_candidates.id", ondelete="CASCADE"), nullable=False
    )
    approval_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("approvals.id"), nullable=False)
    target_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("targets.id"), nullable=False)
    project_id: Mapped[str] = mapped_column(String(64), nullable=False)
    actor_id: Mapped[str] = mapped_column(String(256), nullable=False)
    baseline_sha: Mapped[str] = mapped_column(String(64), nullable=False)
    patch_digest: Mapped[str] = mapped_column(String(80), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="requested")
    attention_from: Mapped[str | None] = mapped_column(String(24), nullable=True)
    applied_commit: Mapped[str | None] = mapped_column(String(64), nullable=True)
    rollback_commit: Mapped[str | None] = mapped_column(String(64), nullable=True)
    runner_job_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    step_job_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    step_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)  # since the last transition
    steps_scheduled: Mapped[int] = mapped_column(Integer, nullable=False, default=0)  # ever; names step jobs
    last_error: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    history: Mapped[list[Any]] = mapped_column(JSONType, nullable=False, default=list)
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    # ADR-0014: the runner's per-stage acceptance evidence and recovery report (kept on failure).
    acceptance: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)


EXPERIMENT_STATUSES = (
    "requested",
    "fault_committed",
    "preparing",
    "running",
    "restore_requested",
    "restore_committed",
    "restoring",
    "restored",
    "restore_failed",
    "cancelled",
    "failed",
    "needs_attention",
)


class LabExperiment(UUIDPrimaryKey, CreatedAtMixin, Base):
    __tablename__ = "lab_experiments"
    __table_args__ = (
        CheckConstraint(_in("status", EXPERIMENT_STATUSES), name="experiment_status"),
        CheckConstraint(_in("execution_mode", ("real", "simulated")), name="experiment_exec_mode"),
        Index("ix_experiment_status", "status", "deadline"),
    )

    target_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("targets.id"), nullable=False)
    scenario_id: Mapped[str] = mapped_column(String(64), nullable=False)
    target_instance_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    target_ref: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    baseline_state: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    ttl_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    deadline: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="requested")
    execution_mode: Mapped[str] = mapped_column(String(16), nullable=False)
    created_by: Mapped[str] = mapped_column(String(256), nullable=False)
    inject_result: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    restore_evidence: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    inject_job_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    restore_job_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    ended_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    # Saga bookkeeping (ADR-0016): outbox step job, bounded retries, transition history.
    step_job_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    step_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    steps_scheduled: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    attention_from: Mapped[str | None] = mapped_column(String(24), nullable=True)
    restore_commit: Mapped[str | None] = mapped_column(String(64), nullable=True)
    restore_reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    restore_requested_by: Mapped[str | None] = mapped_column(String(256), nullable=True)
    history: Mapped[list[Any]] = mapped_column(JSONType, nullable=False, default=list)


JOB_STATUSES = ("queued", "leased", "running", "succeeded", "failed", "cancelled", "dead")


class Job(UUIDPrimaryKey, CreatedAtMixin, UpdatedAtMixin, Base):
    __tablename__ = "jobs"
    __table_args__ = (
        CheckConstraint(_in("status", JOB_STATUSES), name="job_status"),
        CheckConstraint(_in("executor", ("worker", "runner")), name="job_executor"),
        CheckConstraint("attempts >= 0", name="job_attempts"),
        UniqueConstraint("idempotency_key", name="uq_job_idempotency_key"),
        Index("ix_job_claim", "executor", "status", "priority", "created_at"),
        Index("ix_job_lease", "status", "lease_expires_at"),
    )

    kind: Mapped[str] = mapped_column(String(64), nullable=False)
    executor: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued")
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    owner_id: Mapped[str] = mapped_column(String(256), nullable=False)
    project_id: Mapped[str] = mapped_column(String(64), nullable=False)
    target_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    payload_digest: Mapped[str] = mapped_column(String(80), nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(String(256), nullable=True)
    required_capabilities: Mapped[list[Any]] = mapped_column(JSONType, nullable=False, default=list)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    error: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    lease_owner: Mapped[str | None] = mapped_column(String(256), nullable=True)
    lease_token: Mapped[str | None] = mapped_column(String(64), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    timeout_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=600)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    runner_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    # ADR-0015: the control plane's verification of the runner's signed evidence manifest.
    attestation: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)


class Runner(UUIDPrimaryKey, Base):
    __tablename__ = "runners"
    __table_args__ = (
        CheckConstraint(_in("status", ("online", "offline", "draining", "revoked")), name="runner_status"),
        UniqueConstraint("name", name="uq_runner_name"),
    )

    name: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="offline")
    capabilities: Mapped[list[Any]] = mapped_column(JSONType, nullable=False, default=list)
    labels: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    allowed_targets: Mapped[list[Any]] = mapped_column(JSONType, nullable=False, default=list)
    version: Mapped[str] = mapped_column(String(64), nullable=False)
    executor_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    max_concurrency: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    credential_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    credential_expires_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    registered_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
    last_heartbeat_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    # ADR-0015: admin-provisioned node identity. Capabilities, targets and executor kind of a
    # provisioned runner come from this row, never from the runner's registration request.
    provisioned_by: Mapped[str | None] = mapped_column(String(256), nullable=True)
    public_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    key_fingerprint: Mapped[str | None] = mapped_column(String(100), nullable=True)
    enroll_nonce_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    enroll_nonce_expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)


class Artifact(UUIDPrimaryKey, CreatedAtMixin, Base):
    __tablename__ = "artifacts"
    __table_args__ = (Index("ix_artifact_job", "job_id"),)

    job_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    content_type: Mapped[str] = mapped_column(String(128), nullable=False)
    size: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    # SHA-256 of the bytes the runner sent, before redaction (bound into its signed manifest).
    received_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    storage_path: Mapped[str] = mapped_column(Text, nullable=False)
    redaction_version: Mapped[str] = mapped_column(String(16), nullable=False, default="v1")
    uploaded_by: Mapped[str] = mapped_column(String(256), nullable=False)


class AuditEvent(Base):
    """Append-only, SHA-256 hash-chained audit log (adapted from AI Aegis A7)."""

    __tablename__ = "audit_events"
    __table_args__ = (
        UniqueConstraint("seq", name="uq_audit_seq"),
        Index("ix_audit_entity", "entity_type", "entity_id"),
        Index("ix_audit_time", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    seq: Mapped[int] = mapped_column(BigInteger, nullable=False)
    actor_id: Mapped[str] = mapped_column(String(256), nullable=False)
    action: Mapped[str] = mapped_column(String(128), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(128), nullable=False)
    decision: Mapped[str | None] = mapped_column(String(32), nullable=True)
    details: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    prev_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    row_hash: Mapped[str] = mapped_column(String(64), nullable=False)


class IdempotencyRecord(Base):
    __tablename__ = "idempotency_records"

    key: Mapped[str] = mapped_column(String(256), primary_key=True)
    actor_id: Mapped[str] = mapped_column(String(256), primary_key=True)
    method: Mapped[str] = mapped_column(String(8), nullable=False)
    path: Mapped[str] = mapped_column(String(512), nullable=False)
    request_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    response_status: Mapped[int] = mapped_column(Integer, nullable=False)
    response_body: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)


class LLMUsage(UUIDPrimaryKey, CreatedAtMixin, Base):
    __tablename__ = "llm_usage"
    __table_args__ = (Index("ix_llm_usage_time", "created_at"),)

    job_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    purpose: Mapped[str] = mapped_column(String(32), nullable=False)
    profile: Mapped[str] = mapped_column(String(64), nullable=False)
    model: Mapped[str] = mapped_column(String(128), nullable=False)
    prompt_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    outcome: Mapped[str] = mapped_column(String(32), nullable=False)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)


__all__ = [
    "Alert",
    "Approval",
    "Artifact",
    "AuditEvent",
    "Diagnosis",
    "Event",
    "Evidence",
    "FaultSample",
    "IdempotencyRecord",
    "Incident",
    "IncidentTransition",
    "Job",
    "LLMUsage",
    "LabExperiment",
    "PatchCandidate",
    "Project",
    "Relationship",
    "Reproduction",
    "Resource",
    "ResourceAlias",
    "ResourceSnapshot",
    "Runner",
    "SecurityEvent",
    "Silence",
    "SourceStatus",
    "Target",
    "TaskRun",
    "VerificationRun",
]


# Derive GhostTrace event columns for rows inserted by vendored LayerTrace code.
from ghosttrace.db import listeners as _listeners  # noqa: E402,F401
