# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""The single source-code authorization policy for a target's ``allowed_paths``.

Every module that decides whether a repository path may be named, read, sent to a model or
patched goes through this file: diagnosis code-location mapping, RCA context snippets, LLM
hypothesis validation, patch context and the diff policy. The rules are:

* paths are repository-relative POSIX paths; absolute, drive-qualified, backslash, NUL, ``..``
  and surrounding-whitespace paths are never authorized;
* scope is compared by whole path segments, never by string prefix: ``src/service`` covers
  ``src/service`` and ``src/service/x.py`` but NOT ``src/service_evil.py``;
* empty, ``.``, absolute, ``..`` and wildcard scope entries grant nothing;
* reading a file additionally requires a real regular file under the code root, canonicalised
  with AI Aegis ``secure_path_join`` and with no symlink (or junction) on the way.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from pathlib import Path, PurePosixPath

from aegis.utils.security import PathTraversalError, secure_path_join

_DRIVE = re.compile(r"^[A-Za-z]:")
_WILDCARDS = frozenset("*?[")


def normalize_repo_path(path: object) -> PurePosixPath | None:
    """Canonical repository-relative path, or ``None`` when ``path`` cannot name a file in the repo."""

    if not isinstance(path, str) or not path or path != path.strip():
        return None
    if "\\" in path or "\x00" in path or path.startswith("/") or _DRIVE.match(path):
        return None
    candidate = PurePosixPath(path)  # collapses "." segments and duplicate slashes
    if candidate.is_absolute() or ".." in candidate.parts or candidate == PurePosixPath("."):
        return None
    return candidate


def normalize_scope_entry(entry: object) -> PurePosixPath | None:
    """Canonical ``allowed_paths`` entry (a directory or one file), or ``None`` if it grants nothing."""

    if not isinstance(entry, str):
        return None
    text = entry.strip()
    if any(ch in _WILDCARDS for ch in text):
        return None
    return normalize_repo_path(text)


def path_in_scope(path: str | PurePosixPath, entries: Iterable[object]) -> bool:
    """Whole-path-segment scope check: ``path`` equals an entry or lies underneath it."""

    candidate = normalize_repo_path(path.as_posix() if isinstance(path, PurePosixPath) else path)
    if candidate is None:
        return False
    for raw in entries:
        scope = normalize_scope_entry(raw)
        if scope is not None and (candidate == scope or scope in candidate.parents):
            return True
    return False


def resolve_authorized_file(code_root: str | Path, path: str, entries: Iterable[object]) -> Path | None:
    """The real file behind ``path`` when it is in scope and safe to read, else ``None``.

    Requires an absolute code root, an in-scope path, AI Aegis canonicalisation inside the root,
    no symlink/junction on any component and an existing regular file.
    """

    rel = normalize_repo_path(path)
    if rel is None or not path_in_scope(rel, entries):
        return None
    root = Path(code_root)
    if not root.is_absolute():
        return None
    try:
        resolved = Path(secure_path_join(root, rel.as_posix()))
        current = root.resolve()
    except (PathTraversalError, ValueError, OSError):
        return None
    for part in rel.parts:
        current = current / part
        if current.is_symlink():
            return None
    # A junction or any other indirection makes the canonical path differ from the literal one.
    if current != resolved or not resolved.is_file():
        return None
    return resolved


def runtime_path_candidates(runtime_path: str, entries: Iterable[object]) -> Iterator[str]:
    """Repository-relative suffixes of a runtime (stack-frame) path that fall inside the scope.

    ``/app/src/svc/x.py`` yields ``src/svc/x.py`` for scope ``src/svc``. Longest suffix first;
    callers still have to prove the file exists via :func:`resolve_authorized_file`.
    """

    scope = list(entries)
    parts = [p for p in runtime_path.replace("\\", "/").split("/") if p and p != "."]
    for start in range(len(parts)):
        rel = "/".join(parts[start:])
        if path_in_scope(rel, scope):
            yield rel
