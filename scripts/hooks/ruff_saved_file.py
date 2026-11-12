# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Kiro PostFileSave hook: ruff the saved Python file (same configuration as CI).

The save event arrives as JSON on stdin; every string that names an existing
``.py`` file inside the repository is checked. Exit 0 when clean, 1 with the
ruff report otherwise (a non-blocking hook: the report is feedback, not a gate;
CI stays the gate).
"""

from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]


def strings(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from strings(item)


def saved_files(raw: str) -> list[Path]:
    try:
        payload: Any = json.loads(raw) if raw.strip() else {}
    except ValueError:
        payload = raw.split()
    out: list[Path] = []
    for value in strings(payload):
        if not value.endswith(".py") or len(value) > 1024:
            continue
        path = Path(value)
        path = path if path.is_absolute() else ROOT / path
        try:
            path = path.resolve()
            path.relative_to(ROOT)
        except (OSError, ValueError):
            continue
        if path.is_file() and path not in out:
            out.append(path)
    return out


def main() -> int:
    files = saved_files(sys.stdin.read())
    if not files:
        return 0
    ruff = ROOT / ".venv" / ("Scripts" if sys.platform == "win32" else "bin") / "ruff"
    cmd = [str(ruff) if ruff.with_suffix(".exe").exists() or ruff.exists() else "ruff", "check", "--output-format",
           "concise", *[str(f) for f in files]]
    result = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, check=False)  # noqa: S603
    if result.returncode != 0:
        sys.stdout.write(result.stdout[-4000:])
    return 0 if result.returncode == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
