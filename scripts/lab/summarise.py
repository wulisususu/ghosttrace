#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Summarise lab evidence files (scripts/lab/driver.py) into a Markdown table. Every run is listed,
failed ones included; nothing is filtered.

    python3 scripts/lab/summarise.py /var/lib/ghosttrace-evidence/gt-f003-*.json
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def step(facts: dict, name: str) -> dict:  # type: ignore[type-arg]
    return next((s for s in reversed(facts.get("steps", [])) if s["step"] == name), {})


def row(path: Path) -> str:
    f = json.loads(path.read_text())
    inj, res, diag, apply = step(f, "inject"), step(f, "restore"), step(f, "diagnosis"), step(f, "apply")
    cols = [f["kind"], str(f["run"]), f.get("result", "?"), str(inj.get("mode", "")), str(inj.get("attested", "")),
            str(diag.get("category", "")), str(apply.get("status", "")), str(res.get("status", "")),
            str(res.get("verified", "")), (f.get("error") or "")[:120]]
    return "| " + " | ".join(c.replace("|", "/") for c in cols) + " |"


def main(paths: list[str]) -> int:
    print("| kind | run | result | mode | attested | diagnosis | apply | restore | restore verified | error |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    for p in sorted(paths):
        print(row(Path(p)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
