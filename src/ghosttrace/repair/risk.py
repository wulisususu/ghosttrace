# SPDX-License-Identifier: Apache-2.0
# Provenance: upstream-dependency
# Uses: ai-aegis 1.0.3 aegis.app.services.skill_scanner.SkillScannerService (static analysis:
#   network_domain, env_var_read, shell_exec, code_exec, dynamic_import, file_write,
#   base64_literal, compiled_code, symlink_escape) and its severity aggregation.
"""Patch risk = findings AI Aegis' skill scanner reports *after* the patch but not before.

The scanner only scans directories under $HOME or $TMPDIR, so the before/after
versions of the changed files are copied into two temporary directories.
"""

from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path
from typing import Any

from aegis.app.services.skill_scanner import SkillScannerService

SEVERITY_ORDER = {"none": 0, "low": 1, "medium": 2, "high": 3, "critical": 4}


async def _scan_dir(path: Path) -> list[dict[str, Any]]:
    scanner = SkillScannerService(db=None)  # type: ignore[arg-type]  # db is only used for optional AI review
    result = await scanner.scan(str(path), invocation_source="ghosttrace-patch-risk")
    return [f.to_dict() for f in result.findings if f.category not in ("missing_manifest", "scan_limit")]


async def assess_patch_risk(versions: dict[str, tuple[str | None, str]]) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="gt-risk-before-") as before_dir, \
            tempfile.TemporaryDirectory(prefix="gt-risk-after-") as after_dir:
        for rel, (before, after) in versions.items():
            safe = rel.replace("/", "__")
            if before is not None:
                (Path(before_dir) / safe).write_text(before, encoding="utf-8")
            (Path(after_dir) / safe).write_text(after, encoding="utf-8")
        before_findings, after_findings = await asyncio.gather(_scan_dir(Path(before_dir)), _scan_dir(Path(after_dir)))

    def key(f: dict[str, Any]) -> tuple[str, str, str]:
        return (f["file_path"], f["category"], f["excerpt"].strip())

    existing = {key(f) for f in before_findings}
    introduced = [f for f in after_findings if key(f) not in existing]
    for f in introduced:
        f["file_path"] = f["file_path"].replace("__", "/")
    level = max((f.get("severity", "low") for f in introduced), key=lambda s: SEVERITY_ORDER.get(s, 1), default="none")
    return {"scanner": "ai-aegis skill_scanner 1.0.3", "introduced_findings": introduced,
            "preexisting_findings": len(before_findings), "risk_level": level,
            "blocking": SEVERITY_ORDER.get(level, 0) >= SEVERITY_ORDER["high"]}
