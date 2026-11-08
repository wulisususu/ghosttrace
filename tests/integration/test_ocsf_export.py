# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""OCSF 1.3.0 export of tool-execution decisions through the AI Aegis encoder (A11)."""

from __future__ import annotations

import json

import pytest

from ghosttrace.db.models import SecurityEvent
from tests.conftest import AUTH

pytestmark = [pytest.mark.pg, pytest.mark.integration, pytest.mark.security]

SECRET_REASON = "customer note asked to refund order 1001 to card ending 4242"


def _row(decision: str, *, executed: bool, risk: int | None, tool: str) -> SecurityEvent:
    return SecurityEvent(
        project_id="prj_demo", source="aegis_in_process", provider_status="available", rule_id="aegis.boundary",
        rule_ids=["aegis.boundary", "community.injection"], tool_name=tool, action_digest="sha256:" + "d" * 64,
        decision=decision, executed=executed, risk_score=risk, signals=[], reason=SECRET_REASON,
        trace_id="a" * 32, task_id="task-ocsf-1", actor_id="support-agent",
    )


async def test_security_events_export_as_ocsf_process_activity(api, session) -> None:  # type: ignore[no-untyped-def]
    session.add_all([
        _row("allow", executed=True, risk=20, tool="get_order"),
        _row("deny", executed=False, risk=90, tool="delete_customer_data"),
    ])
    await session.commit()

    response = await api.get("/api/v1/security/events/export", headers=AUTH["viewer"])
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["format"], body["ocsf_version"], body["redaction"]) == ("ocsf", "1.3.0", "standard")
    allowed, denied = body["events"]
    for event in (allowed, denied):
        assert (event["class_uid"], event["category_uid"], event["class_name"]) == (1007, 1, "Process Activity")
        assert event["raw_data"] is None
        assert event["metadata"]["version"] == "1.3.0"
    assert allowed["process"]["name"] == "get_order" and allowed["unmapped"]["action"] == "allow"
    assert allowed["severity_id"] == 2  # low (Aegis read risk)
    assert denied["unmapped"]["action"] == "block" and denied["severity_id"] == 5  # critical
    assert denied["unmapped"]["ghosttrace"]["executed"] is False
    assert denied["unmapped"]["ghosttrace"]["rule_ids"] == ["aegis.boundary", "community.injection"]
    assert SECRET_REASON not in json.dumps(body)

    minimal = (await api.get("/api/v1/security/events/export?redaction=minimal&decision=deny",
                             headers=AUTH["viewer"])).json()
    assert len(minimal["events"]) == 1
    assert minimal["events"][0]["process"] == {"name": "redacted", "uid": ""}
    assert "rule_ids" not in minimal["events"][0]["unmapped"]["ghosttrace"]

    refused = await api.get("/api/v1/security/events/export?redaction=full", headers=AUTH["viewer"])
    assert refused.status_code == 422
    assert (await api.get("/api/v1/security/events/export")).status_code == 401
