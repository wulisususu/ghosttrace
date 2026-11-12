# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Kiro PreToolUse hook: refuse agent edits under ``src/ghosttrace/_vendor/``.

Vendored LayerTrace code is imported verbatim and adapted only by
``scripts/vendor_layertrace.py`` in a separate, reviewed commit (ADR-0002,
project rules §2.2). GhostTrace changes go into shims, never into the vendor
tree. The hook reads the tool call as JSON on stdin and exits 2 (block) when any
path-like value in it points into the vendor tree; anything else exits 0.

The hook can only see file tools. A shell command that edits the tree is not
covered; CI's reuse ledger and review remain the backstop.
"""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Iterator
from typing import Any

VENDOR = re.compile(r"(^|[\\/\s\"'=])src[\\/]ghosttrace[\\/]_vendor([\\/\s\"']|$)", re.IGNORECASE)


def strings(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from strings(item)


def main() -> int:
    raw = sys.stdin.read()
    try:
        payload: Any = json.loads(raw) if raw.strip() else {}
    except ValueError:
        payload = raw  # still scan the raw text
    hits = sorted({s for s in strings(payload) if len(s) < 1024 and VENDOR.search(s)})
    if hits:
        sys.stderr.write(
            "BLOCKED: src/ghosttrace/_vendor/ is vendored upstream code and must not be edited by the agent "
            "(ADR-0002, project rules 2.2). Put GhostTrace changes in a shim outside the vendor tree. "
            f"Paths: {', '.join(hits[:5])}\n")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
