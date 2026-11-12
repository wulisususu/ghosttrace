# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""The Kiro PreToolUse hook that blocks agent edits of the vendored tree."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parents[2] / "scripts" / "hooks" / "deny_vendor_edit.py"


def run(payload: object) -> subprocess.CompletedProcess[str]:
    text = payload if isinstance(payload, str) else json.dumps(payload)
    return subprocess.run([sys.executable, str(HOOK)], input=text, capture_output=True, text=True, check=False)


@pytest.mark.parametrize("path", [
    "src/ghosttrace/_vendor/layertrace/apps/control_plane/inventory/service.py",
    r"d:\ghosttrace\src\ghosttrace\_vendor\layertrace\x.py",
    "/opt/ghosttrace/src/ghosttrace/_vendor",
])
def test_vendor_paths_are_blocked(path: str) -> None:
    out = run({"tool_name": "str_replace", "tool_input": {"path": path, "oldStr": "a", "newStr": "b"}})
    assert out.returncode == 2 and "BLOCKED" in out.stderr


@pytest.mark.parametrize("payload", [
    {"tool_name": "fs_write", "tool_input": {"path": "src/ghosttrace/ingestion/service.py", "text": "x"}},
    {"tool_name": "fs_write", "tool_input": {"path": "src/ghosttrace/vendor_notes.py", "text": "_vendor"}},
    "",
])
def test_other_edits_pass(payload: object) -> None:
    assert run(payload).returncode == 0


def test_non_json_input_is_still_scanned() -> None:
    assert run("edit src/ghosttrace/_vendor/layertrace/a.py").returncode == 2
