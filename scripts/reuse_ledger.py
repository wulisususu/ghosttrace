#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Upstream-reuse ledger (project rules §2.3).

Counts non-blank, non-comment Python lines under ``src/ghosttrace`` by the
``# Provenance:`` header of each file:

* upstream-vendored   – LayerTrace files copied into ``_vendor`` (mechanical edits only)
* upstream-adapted    – upstream algorithm kept, data layer/glue changed
* upstream-dependency – GhostTrace module whose core work is calling AI Aegis /
                        vendored LayerTrace code (thin adapters)
* original            – GhostTrace logic (includes shims)

``--check`` fails when a file under ``src/ghosttrace`` lacks a provenance header.
The share is reported, not enforced: the rules ask for a 65–75 % band and an
explanation when outside it.

``--scope all`` (default) counts every module under ``src/ghosttrace``.
``--scope core`` follows the enumeration in rules §2.3 (ingestion, correlation,
diagnosis, reproduction, repair, verification, policy, audit, lab, jobs …) and
leaves out the HTTP/CLI surface and settings (``api/``, ``cli.py``,
``config.py``).  Both numbers are reported in docs/upstream-integration.md; no
file is reclassified to move either of them.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "ghosttrace"
EXCLUDED_PARTS = {"migrations"}
NON_CORE = ("api/", "cli.py", "config.py")  # relative to src/ghosttrace
CATEGORIES = ("upstream-vendored", "upstream-adapted", "upstream-dependency", "original")
_HEADER = re.compile(r"^# Provenance:\s*([a-z\-]+)", re.MULTILINE)


def code_lines(text: str) -> int:
    count = 0
    in_doc = False
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith(('"""', "'''")):
            quote = line[:3]
            if not (line.count(quote) >= 2 and len(line) > 3):
                in_doc = not in_doc
            continue
        if in_doc:
            continue
        count += 1
    return count


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--scope", choices=("all", "core"), default="all")
    args = parser.parse_args()
    totals: dict[str, int] = defaultdict(int)
    missing: list[str] = []
    per_file: list[tuple[str, str, int]] = []
    for path in sorted(SRC.rglob("*.py")):
        rel = path.relative_to(ROOT)
        if EXCLUDED_PARTS & set(path.parts):
            continue
        inner = path.relative_to(SRC).as_posix()
        if args.scope == "core" and inner.startswith(NON_CORE):
            continue
        text = path.read_text(encoding="utf-8")
        lines = code_lines(text)
        if path.name == "__init__.py" and lines == 0:
            continue
        match = _HEADER.search(text[:2000])
        category = match.group(1) if match else "missing"
        if category not in CATEGORIES:
            missing.append(str(rel))
            continue
        totals[category] += lines
        per_file.append((str(rel), category, lines))
    upstream = totals["upstream-vendored"] + totals["upstream-adapted"] + totals["upstream-dependency"]
    total = upstream + totals["original"]
    share = (upstream / total * 100) if total else 0.0
    report = {
        "lines": dict(totals),
        "upstream_lines": upstream,
        "total_lines": total,
        "upstream_share_percent": round(share, 1),
        "target_band_percent": [65, 75],
        "scope": args.scope,
        "files_missing_header": missing,
    }
    if args.json:
        print(json.dumps({**report, "files": per_file}, indent=2))
    else:
        for key in CATEGORIES:
            print(f"{key:22s} {totals[key]:7d}")
        print(f"{'upstream share':22s} {share:6.1f}%  (target 65–75%, scope={args.scope})")
        if missing:
            print("files without provenance header:\n  " + "\n  ".join(missing))
    if args.check and missing:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
