# SPDX-License-Identifier: Apache-2.0
# Provenance: upstream-dependency
# Uses: ai-aegis 1.0.3 aegis.app.services.immune_learning (extract_behavior_profile, ImmuneMatcher,
#   AntibodyPattern — LCS-based behaviour similarity) to recognise repeated tool calls.
"""Agent tool-call loop detection (rule R13, PRD GT-F006 / brief GT-F003).

Tool spans of one trace are turned into an AI Aegis behaviour profile and
matched against a "same tool N times" antibody. A match yields a derived
``agent.tool_loop`` event (provenance ``inferred``, citing the trace) that the
incident detector and evaluator R13 consume.
"""

from __future__ import annotations

import uuid
from collections import Counter, defaultdict
from datetime import UTC, datetime
from typing import Any

from aegis.app.services.immune_learning import (
    AntibodyPattern,
    ImmuneMatcher,
    extract_behavior_profile,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ghosttrace.config import get_settings
from ghosttrace.db.models import Event, Project

REPEAT_THRESHOLD = 5


def _antibody(tool: str) -> AntibodyPattern:
    return AntibodyPattern(antibody_id=f"gt-loop-{tool}"[:64], name=f"repeated {tool}", status="active",
                           tool_sequence=(tool,) * REPEAT_THRESHOLD, similarity_threshold=0.95, max_score_delta=20)


def detect_loop(tool_sequence: list[str]) -> dict[str, Any] | None:
    counts = Counter(tool_sequence)
    tool, repeats = counts.most_common(1)[0] if counts else (None, 0)
    if not tool or repeats < REPEAT_THRESHOLD:
        return None
    profile = extract_behavior_profile(
        [{"event_type": "before_tool_call", "payload": {"tool_name": name}} for name in tool_sequence]
    )
    result = ImmuneMatcher([_antibody(tool)]).match(profile)
    match = next((m for m in result.matches if m.effective), None)
    if match is None:
        return None
    return {"tool_name": tool, "repeat_count": repeats,
            "aegis_profile": {"antibody": match.antibody_id, "similarity": match.similarity,
                              "matched_features": list(match.matched_features)}}


async def loop_post_processor(session: AsyncSession, project: Project, fresh: list[Event]) -> None:
    traces = {e.trace_id for e in fresh if e.trace_id and e.type == "span.ended" and (e.payload or {}).get("tool_name")}
    if not traces:
        return
    rows = (await session.execute(select(Event).where(Event.project_id == project.uuid, Event.trace_id.in_(traces),
                                                      Event.type == "span.ended")
                                  .order_by(Event.occurred_at))).scalars().all()
    by_trace: dict[str, list[Event]] = defaultdict(list)
    for row in rows:
        by_trace[row.trace_id or ""].append(row)
    for trace_id, spans in by_trace.items():
        tools = [s for s in spans if (s.payload or {}).get("tool_name") and (s.payload or {}).get("span_kind") == "server"]
        found = detect_loop([str(s.payload["tool_name"]) for s in tools])
        if found is None:
            continue
        event_id = f"derived:loop:{trace_id}:{found['tool_name']}"
        exists = (await session.execute(select(Event.id).where(Event.project_id == project.uuid,
                                                               Event.event_id == event_id))).scalar_one_or_none()
        if exists:
            continue
        agent = next((s for s in spans if (s.payload or {}).get("agent_name")), None)
        anchor = agent or tools[-1]
        task_id = (anchor.correlation or {}).get("task_id")
        session.add(Event(
            event_id=event_id, tenant_id=uuid.UUID(get_settings().tenant_id), project_id=project.uuid,
            resource_id=anchor.resource_id, resource_ref=anchor.resource_ref, type="agent.tool_loop",
            occurred_at=tools[-1].occurred_at, observed_at=datetime.now(UTC), severity="error",
            payload={**found, "tool_span_event_ids": [str(t.id) for t in tools][-20:]},
            correlation={"trace_id": trace_id, **({"task_id": task_id} if task_id else {})},
            source="ghosttrace:loop-detector", provenance="inferred", source_type="live_execution",
        ))
    await session.flush()
