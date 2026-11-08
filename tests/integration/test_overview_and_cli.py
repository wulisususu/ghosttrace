# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Console overview / cross-incident lists, the CLI, and OpenAPI drift."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from ghosttrace import cli
from ghosttrace.config import REPO_ROOT
from tests.conftest import AUTH

pytestmark = [pytest.mark.pg, pytest.mark.integration]


async def test_overview_counts_come_from_the_database(api) -> None:
    assert (await api.get("/api/v1/overview")).status_code == 401
    empty = (await api.get("/api/v1/overview", headers=AUTH["viewer"])).json()
    assert empty["tasks"]["total"] == 0 and empty["incidents"]["open"] == 0
    assert empty["verified_fixes"] == 0 and empty["runners"] == {"online": 0, "real": 0}

    body = {"tool_name": "export_customer_data", "arguments": {"destination": "x"}, "session_id": "ov-1",
            "actor_id": "agent-x"}
    assert (await api.post("/api/v1/security/decide", json=body, headers=AUTH["ingest"])).json()["decision"] == "deny"
    after = (await api.get("/api/v1/overview", headers=AUTH["viewer"])).json()
    assert after["security"] == {"denied_24h": 1, "executed_after_deny": 0}


async def test_cross_incident_lists_are_bounded(api) -> None:
    for path in ("/api/v1/reproductions", "/api/v1/patches", "/api/v1/verifications"):
        r = await api.get(path, headers=AUTH["viewer"])
        assert r.status_code == 200 and r.json() == []
        assert (await api.get(path + "?limit=500", headers=AUTH["viewer"])).status_code == 422
    assert (await api.get("/api/v1/patches?status=proposed", headers=AUTH["viewer"])).json() == []


def test_cli_export_openapi_and_lab_commands_are_honest(settings, tmp_path: Path, capsys) -> None:  # type: ignore[no-untyped-def]
    out = tmp_path / "openapi.json"
    assert cli.main(["export-openapi", str(out)]) == 0
    spec = json.loads(out.read_text())
    assert "/api/v1/overview" in spec["paths"]
    for argv in (["demo", "GT-F001"], ["verify-demo"], ["lab", "restore-all"]):
        assert cli.main(argv) == 2
        assert "NOT_RUN" in capsys.readouterr().out


def test_committed_openapi_matches_the_app(settings) -> None:  # type: ignore[no-untyped-def]
    """docs/api/openapi.json (source of the web console's types) must not drift."""

    from ghosttrace.api.app import create_app

    committed = json.loads((REPO_ROOT / "docs" / "api" / "openapi.json").read_text())
    live = json.loads(json.dumps(create_app().openapi(), sort_keys=True))
    assert sorted(live["paths"]) == sorted(committed["paths"]), "run: python -m ghosttrace.cli export-openapi"
    assert live["components"]["schemas"] == committed["components"]["schemas"]
