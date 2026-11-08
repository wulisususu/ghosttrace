# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Strict unified-diff parser and policy validator (PRD FR-06, §13.2 item 3).

Rejected outright: deletions, renames/copies, binary patches, mode changes,
symlinks, absolute or ``..`` paths, files outside the target's allowed paths,
new files outside ``allow_new_files``, denied globs (dependency/lock/env files),
oversized patches. Paths are canonicalised with AI Aegis ``secure_path_join``.
"""

from __future__ import annotations

import fnmatch
import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from aegis.utils.security import PathTraversalError, secure_path_join

_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
DEFAULT_DENY = ("**/pyproject.toml", "**/uv.lock", "**/*.lock", "**/.env*", "**/requirements*.txt",
                "faults/**", "regression/**", ".git/**", "**/.github/**")


class DiffError(ValueError):
    pass


@dataclass
class Hunk:
    old_start: int
    old_len: int
    new_start: int
    new_len: int
    lines: list[str] = field(default_factory=list)


@dataclass
class FilePatch:
    old_path: str | None
    new_path: str | None
    hunks: list[Hunk] = field(default_factory=list)
    is_new: bool = False
    is_delete: bool = False
    is_rename: bool = False
    is_binary: bool = False
    mode_change: bool = False

    @property
    def path(self) -> str:
        return self.new_path or self.old_path or ""

    @property
    def additions(self) -> int:
        return sum(1 for h in self.hunks for line in h.lines if line.startswith("+"))

    @property
    def deletions(self) -> int:
        return sum(1 for h in self.hunks for line in h.lines if line.startswith("-"))


def _strip(path: str) -> str | None:
    path = path.strip().split("\t", 1)[0]
    if path == "/dev/null":
        return None
    if path.startswith(("a/", "b/")):
        path = path[2:]
    return path


def parse_unified_diff(text: str) -> list[FilePatch]:
    if not text.strip():
        raise DiffError("empty diff")
    files: list[FilePatch] = []
    current: FilePatch | None = None
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("diff --git "):
            header = re.match(r"^diff --git (\S+) (\S+)$", line)
            current = FilePatch(old_path=_strip(header.group(1)) if header else None,
                                new_path=_strip(header.group(2)) if header else None)
            current.hunks = []
            files.append(current)
        elif line.startswith(("rename from", "rename to", "copy from", "copy to", "similarity index")):
            if current is None:
                raise DiffError("rename/copy outside a file header")
            current.is_rename = True
        elif line.startswith(("old mode", "new mode")):
            if current is not None:
                current.mode_change = True
        elif line.startswith("new file mode"):
            if current is not None:
                current.is_new = True
                if not line.rstrip().endswith("100644"):
                    current.mode_change = True
        elif line.startswith("deleted file mode"):
            if current is not None:
                current.is_delete = True
        elif line.startswith(("Binary files", "GIT binary patch")):
            if current is None:
                current = FilePatch(old_path=None, new_path=None)
                files.append(current)
            current.is_binary = True
        elif line.startswith("--- "):
            if current is None or current.hunks or getattr(current, "_headers_seen", False):
                current = FilePatch(old_path=None, new_path=None)
                files.append(current)
            current._headers_seen = True  # type: ignore[attr-defined]
            current.old_path = _strip(line[4:])
            if i + 1 >= len(lines) or not lines[i + 1].startswith("+++ "):
                raise DiffError("'---' header without '+++' header")
            i += 1
            current.new_path = _strip(lines[i][4:])
            if current.old_path is None:
                current.is_new = True
            if current.new_path is None:
                current.is_delete = True
        elif line.startswith("@@"):
            if current is None:
                raise DiffError("hunk without file header")
            m = _HUNK.match(line)
            if not m:
                raise DiffError(f"malformed hunk header: {line[:80]}")
            hunk = Hunk(int(m.group(1)), int(m.group(2) or 1), int(m.group(3)), int(m.group(4) or 1))
            current.hunks.append(hunk)
            old_seen = new_seen = 0
            while i + 1 < len(lines) and (old_seen < hunk.old_len or new_seen < hunk.new_len):
                nxt = lines[i + 1]
                if nxt.startswith("\\"):
                    i += 1
                    continue
                if not nxt or nxt[0] not in " +-":
                    if nxt == "":
                        nxt = " "
                    else:
                        raise DiffError(f"unexpected line inside hunk: {nxt[:80]}")
                hunk.lines.append(nxt)
                if nxt[0] in " -":
                    old_seen += 1
                if nxt[0] in " +":
                    new_seen += 1
                i += 1
            if old_seen != hunk.old_len or new_seen != hunk.new_len:
                raise DiffError("hunk line counts do not match its header")
        elif line.startswith("index ") or line.strip() == "":
            pass
        elif current is None:
            pass  # leading prose (e.g. a model's preamble) is ignored, never applied
        else:
            raise DiffError(f"unexpected line in diff: {line[:80]}")
        i += 1
    files = [f for f in files if f.old_path or f.new_path or f.is_binary]
    if not files:
        raise DiffError("diff contains no file changes")
    return files


def path_in_scope(path: str, entries: list[str] | tuple[str, ...]) -> bool:
    """Whole-path-segment scope check (never a raw string prefix).

    An entry names a directory (``src/service`` or ``src/service/``) or one file; ``path`` is in
    scope when it equals the entry or lies underneath it. ``src/service`` therefore does NOT cover
    ``src/service_evil.py``. Empty, ``.``, absolute, ``..`` or wildcard entries grant nothing.
    """

    candidate = PurePosixPath(path)
    if not path or candidate.is_absolute() or ".." in candidate.parts:
        return False
    for raw in entries:
        entry = str(raw).strip()
        if not entry or any(ch in entry for ch in "*?[") or entry.startswith("/"):
            continue
        scope = PurePosixPath(entry)
        if scope == PurePosixPath(".") or ".." in scope.parts:
            continue
        if candidate == scope or scope in candidate.parents:
            return True
    return False


@dataclass
class PatchPolicy:
    code_root: Path
    allowed_paths: list[str]
    allow_new_files: list[str] = field(default_factory=list)
    deny_globs: list[str] = field(default_factory=lambda: list(DEFAULT_DENY))
    max_files: int = 4
    max_changed_lines: int = 80
    max_bytes: int = 64_000

    @classmethod
    def for_target(cls, target: Any, code_root: Path) -> PatchPolicy:
        scope = target.repair_scope or {}
        return cls(code_root=code_root, allowed_paths=list(target.allowed_paths),
                   allow_new_files=list(scope.get("allow_new_files", [])),
                   deny_globs=list(DEFAULT_DENY) + list(scope.get("deny_globs", [])),
                   max_files=int(scope.get("max_files", 4)), max_changed_lines=int(scope.get("max_changed_lines", 80)))


def validate_patch(text: str, policy: PatchPolicy) -> tuple[list[FilePatch], list[str]]:
    """Returns (files, violations). Any violation means the patch must not be applied."""

    violations: list[str] = []
    if len(text.encode()) > policy.max_bytes:
        return [], [f"patch exceeds {policy.max_bytes} bytes"]
    try:
        files = parse_unified_diff(text)
    except DiffError as exc:
        return [], [f"invalid unified diff: {exc}"]
    if len(files) > policy.max_files:
        violations.append(f"patch touches {len(files)} files (max {policy.max_files})")
    changed = sum(f.additions + f.deletions for f in files)
    if changed > policy.max_changed_lines:
        violations.append(f"patch changes {changed} lines (max {policy.max_changed_lines})")
    for f in files:
        path = f.path
        if f.is_binary:
            violations.append(f"{path or '?'}: binary patches are not allowed")
        if f.is_delete:
            violations.append(f"{path}: file deletion is not allowed")
        if f.is_rename:
            violations.append(f"{path}: renames/copies are not allowed")
        if f.mode_change:
            violations.append(f"{path}: file mode changes are not allowed")
        if f.old_path and f.new_path and f.old_path != f.new_path:
            violations.append(f"{path}: path change is not allowed")
        if not path or path.startswith("/") or ".." in Path(path).parts:
            violations.append(f"{path or '?'}: path must be relative and inside the repository")
            continue
        try:
            resolved = Path(secure_path_join(policy.code_root, path))
        except (PathTraversalError, ValueError):
            violations.append(f"{path}: fails path canonicalization")
            continue
        if resolved.is_symlink() or any(p.is_symlink() for p in resolved.parents if policy.code_root in p.parents):
            violations.append(f"{path}: symlinks are not allowed")
        if any(fnmatch.fnmatch(path, g) or fnmatch.fnmatch("/" + path, g) for g in policy.deny_globs):
            violations.append(f"{path}: matches a denied pattern")
        in_allowed = path_in_scope(path, policy.allowed_paths)
        if f.is_new:
            if not path_in_scope(path, policy.allow_new_files):
                violations.append(f"{path}: new files are only allowed under {policy.allow_new_files}")
        elif not in_allowed:
            violations.append(f"{path}: outside the target's allowed paths")
        if not f.is_new and not resolved.exists():
            violations.append(f"{path}: does not exist at the baseline")
        if not f.hunks and not f.is_binary:
            violations.append(f"{path}: no hunks")
    return files, violations


def diff_digest(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode()).hexdigest()


def stats(files: list[FilePatch]) -> dict[str, Any]:
    return {"files": len(files), "additions": sum(f.additions for f in files),
            "deletions": sum(f.deletions for f in files),
            "per_file": [{"path": f.path, "additions": f.additions, "deletions": f.deletions, "new": f.is_new}
                         for f in files]}
