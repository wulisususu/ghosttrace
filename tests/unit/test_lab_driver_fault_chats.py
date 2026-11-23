# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Strict check 1b of the lab driver (GT-F002): the fault chats must fail *because of the injected fault*.

Run 2 (2026-11-23) chat 1 answered HTTP 500 with no task: the agent could not reach the MCP server while
the lab recreated it. The agent now reports that as a structured ``mcp_unreachable`` failure; it must not
satisfy check 1b, which before only looked at ``status == "failed"``.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "docs" / "evidence" / "lab-2026-11-23"


@pytest.fixture(scope="module")
def driver():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location("lab_driver_under_test", ROOT / "scripts" / "lab" / "driver.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)  # no token is read at import
    return module


CATEGORY = "dependency.connection_refused"


def refused(tool: str = "track_shipping") -> dict:
    return {"status": "failed", "task_id": "t", "trace_id": "x", "failed_tools": [{"tool": tool, "error_class": "connection_refused"}]}


def test_chats_failed_by_the_injected_fault_pass(driver) -> None:  # type: ignore[no-untyped-def]
    ok, values = driver.fault_chats_check([refused(), refused(), refused()], "track_shipping", CATEGORY)
    assert ok and values["expected_error_class"] == "connection_refused"


@pytest.mark.parametrize("bad", [
    {"status": "failed", "task_id": "t", "failed_tools": [{"tool": "track_shipping", "error_class": "mcp_unreachable"}]},
    {"status": None, "task_id": None, "trace_id": None, "failed_tools": None},  # the run 2 HTTP 500
    {"status": "failed", "task_id": "t", "failed_tools": []},
    {"status": "failed", "task_id": "t", "failed_tools": [{"tool": "get_order", "error_class": "connection_refused"}]},
    {"status": "failed", "task_id": "t", "failed_tools": [{"tool": "track_shipping", "error_class": "connection_refused"},
                                                          {"tool": "get_order", "error_class": "mcp_unreachable"}]},
    {"status": "succeeded", "task_id": "t", "failed_tools": []},
])
def test_a_chat_that_failed_for_another_reason_fails_the_check(driver, bad) -> None:  # type: ignore[no-untyped-def]
    ok, _ = driver.fault_chats_check([bad, refused(), refused()], "track_shipping", CATEGORY)
    assert not ok


def test_no_tool_or_category_fails_closed(driver) -> None:  # type: ignore[no-untyped-def]
    assert not driver.fault_chats_check([refused()], None, CATEGORY)[0]
    assert not driver.fault_chats_check([refused()], "track_shipping", None)[0]
    assert not driver.fault_chats_check([], "track_shipping", CATEGORY)[0]


def test_run_2_record_still_fails_check_1b(driver) -> None:  # type: ignore[no-untyped-def]
    facts = json.loads((EVIDENCE / "mcp-2.json").read_text())
    chats = next(s for s in facts["steps"] if s["step"] == "fault_chats")["chats"]
    ok, values = driver.fault_chats_check(chats, "track_shipping", CATEGORY)
    assert not ok and values["legacy_record"] is True and values["chats"] == [None, "failed", "failed"]
