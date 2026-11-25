# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Where a refused address is declared (spec ``mcp-config-repair``, requirement 1).

A configuration rule (R11) names the address a caller could not reach. This module looks for the
line that declares that ``host:port`` in the target's authorized non-code files, at the lab
repository HEAD (the configuration that is actually deployed), so a repair has a precise,
evidence-backed location. Only explicitly allowed *files* are searched: never a directory, never a
Python file, never a denied glob (``.env*``, lock files), never a symlink. Nothing here knows any
particular service, port or file.
"""

from __future__ import annotations

import fnmatch
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from ghosttrace.lab.repository import GitError, LabRepo

MAX_FILE_BYTES = 256 * 1024


def address_needles(addresses: list[str]) -> list[str]:
    """``http://order-api:8199/x`` → ``order-api:8199``; addresses without a port are skipped."""

    needles: list[str] = []
    for raw in addresses:
        text = str(raw).strip()
        parts = urlsplit(text if "://" in text else f"//{text}")
        try:
            port = parts.port
        except ValueError:
            continue
        if parts.hostname and port:
            needle = f"{parts.hostname}:{port}"
            if needle not in needles:
                needles.append(needle)
    return needles


def candidate_files(target: Any) -> list[str]:
    """Allowed paths that name a single non-Python file and are not denied by the repair scope."""

    deny = list((target.repair_scope or {}).get("deny_globs") or [])
    out: list[str] = []
    for entry in target.allowed_paths or []:
        rel = str(entry).strip()
        if not rel or rel.endswith("/") or rel.endswith(".py") or rel.startswith("/") or ".." in Path(rel).parts:
            continue
        if any(fnmatch.fnmatch(rel, g) or fnmatch.fnmatch(Path(rel).name, g.rsplit("/", 1)[-1]) for g in deny):
            continue
        out.append(rel)
    return out


def _read(target: Any, rel: str) -> str | None:
    if target.lab_repo_path:
        try:
            repo = LabRepo(Path(target.lab_repo_path))
            head = repo.head()
            if rel not in repo.regular_files(head):
                return None  # absent, a directory or a symlink at the deployed HEAD
            text = repo.show(head, rel)
            return text if len(text.encode()) <= MAX_FILE_BYTES else None
        except GitError:
            pass
    base = Path(target.code_ref or "")
    path = base / rel
    if not str(target.code_ref or "") or path.is_symlink() or not path.is_file():
        return None
    if path.stat().st_size > MAX_FILE_BYTES:
        return None
    return path.read_text(encoding="utf-8", errors="replace")


def locate_declaration(target: Any, addresses: list[str]) -> dict[str, Any] | None:
    """First authorized line declaring one of the refused addresses, or ``None``."""

    needles = address_needles(addresses)
    if target is None or not needles:
        return None
    for rel in candidate_files(target):
        text = _read(target, rel)
        if text is None:
            continue
        for number, line in enumerate(text.splitlines(), start=1):
            if line.lstrip().startswith("#"):
                continue
            hit = next((n for n in needles if n in line), None)
            if hit:
                return {"file": rel, "line": number, "function": None, "authorized": True, "matched": hit,
                        "source": "config_declaration", "repository": target.name}
    return None
