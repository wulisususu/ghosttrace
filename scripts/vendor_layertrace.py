#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Apply GhostTrace's mechanical adaptations to vendored LayerTrace sources.

The vendored files under ``src/ghosttrace/_vendor/layertrace`` are first
committed byte-for-byte from LayerTrace@2c50073.  This tool then performs the
only allowed mechanical changes (project rules §2.2.5):

* rewrite top-level LayerTrace import roots (``apps.``, ``agents.``,
  ``packages.``, ``workloads.``) to the vendored namespace;
* prepend an SPDX/provenance header naming the upstream file and commit;
* write ``UPSTREAM.md`` with the SHA-256 of every original upstream file.

It is idempotent.  Behavioural adaptations are done by hand in separate
commits and listed in ``UPSTREAM.md``.
"""

from __future__ import annotations

import hashlib
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "src/ghosttrace/_vendor/layertrace"
UPSTREAM_CHECKOUT = ROOT / "LayerTrace"
COMMIT = "2c500731c4011d1a0d510856ae82956e54cec531"
PREFIX = "ghosttrace._vendor.layertrace"
ROOTS = ("apps", "agents", "packages", "workloads")
HEADER_MARK = "# Provenance: upstream-vendored"

_IMPORT_RE = re.compile(
    r"^(?P<indent>\s*)(?P<kw>from|import)\s+(?P<root>" + "|".join(ROOTS) + r")(?P<rest>[\.\s])",
    re.MULTILINE,
)


def rewrite_imports(text: str) -> str:
    def repl(match: re.Match[str]) -> str:
        return f"{match['indent']}{match['kw']} {PREFIX}.{match['root']}{match['rest']}"

    text = _IMPORT_RE.sub(repl, text)
    # importlib / subprocess module strings such as "apps.control_plane.diagnosis.evaluators.r0"
    text = re.sub(r'"(apps\.control_plane\.[a-z0-9_\.]+)"', rf'"{PREFIX}.\1"', text)
    return text


def header(rel: Path) -> str:
    return (
        "# SPDX-License-Identifier: Apache-2.0\n"
        f"{HEADER_MARK}\n"
        f"# Upstream: LayerTrace@{COMMIT}:{rel.as_posix()}\n"
        "# Copyright (c) LayerTrace Project. Modifications Copyright (c) 2026 GhostTrace contributors.\n"
        "# Changes: see src/ghosttrace/_vendor/layertrace/UPSTREAM.md\n"
    )


def main() -> int:
    rows = []
    for path in sorted(VENDOR.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(VENDOR)
        if "__pycache__" in rel.parts or path.suffix == ".pyc":
            continue  # interpreter byte-code, never part of the vendored sources
        if rel.parts[0] == "tests" or rel.name in {"UPSTREAM.md", "UPSTREAM_FILES.md", "__init__.py"}:
            continue
        if path.suffix == ".py" and "Provenance: original" in path.read_text(encoding="utf-8"):
            continue  # GhostTrace shim, not an upstream file
        original = UPSTREAM_CHECKOUT / rel
        digest = (
            hashlib.sha256(original.read_bytes()).hexdigest() if original.exists() else "(not upstream)"
        )
        rows.append((rel.as_posix(), digest))
        if path.suffix != ".py":
            continue
        text = path.read_text(encoding="utf-8")
        if HEADER_MARK in text or "Provenance: original" in text:
            continue  # already adapted, or a GhostTrace shim
        path.write_text(header(rel) + rewrite_imports(text), encoding="utf-8")
    for directory in sorted({p.parent for p in VENDOR.rglob("*.py")} | {VENDOR}):
        init = directory / "__init__.py"
        if not init.exists() and "tests" not in directory.relative_to(VENDOR).parts:
            init.write_text("", encoding="utf-8")
    lines = [f"| `{rel}` | `{digest[:16]}` |" for rel, digest in rows]
    (VENDOR / "UPSTREAM_FILES.md").write_text(
        "# Vendored LayerTrace files\n\n"
        f"Upstream: https://github.com/chennaji9/LayerTrace @ `{COMMIT}` (Apache-2.0)\n\n"
        "| File | SHA-256 of original (first 16 hex) |\n|---|---|\n" + "\n".join(lines) + "\n",
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
