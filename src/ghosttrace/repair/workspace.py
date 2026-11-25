# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Throwaway git worktrees of the authorized lab repository for patch checks.

A worktree is created at the baseline SHA, the candidate diff is checked with
``git apply --check`` and applied there only; the lab repository's own working
tree and GhostTrace's source tree are never modified here.
"""

from __future__ import annotations

import contextlib
import uuid
from collections.abc import Iterator
from pathlib import Path

from ghosttrace.config import get_settings
from ghosttrace.lab.repository import GitError, LabRepo, _git


class PatchConflict(RuntimeError):
    pass


@contextlib.contextmanager
def worktree(repo: LabRepo, sha: str) -> Iterator[Path]:
    root = get_settings().ghosttrace_worktree_root
    dest = root / f"wt-{uuid.uuid4().hex[:12]}"
    repo.add_worktree(sha, dest)
    try:
        yield dest
    finally:
        repo.remove_worktree(dest)


def apply_in_worktree(path: Path, diff: str) -> None:
    try:
        _git(path, "apply", "--check", "--whitespace=nowarn", "-", input_text=diff)
        _git(path, "apply", "--whitespace=nowarn", "-", input_text=diff)
    except GitError as exc:
        raise PatchConflict(str(exc)) from exc


def file_versions(repo: LabRepo, sha: str, diff: str, rel_paths: list[str]) -> dict[str, tuple[str | None, str]]:
    """(before, after) contents for each changed path, computed in a throwaway worktree."""

    return apply_and_render(repo, sha, diff, rel_paths)[0]


def apply_and_render(repo: LabRepo, sha: str, diff: str,
                     rel_paths: list[str]) -> tuple[dict[str, tuple[str | None, str]], str]:
    """Apply ``diff`` at ``sha`` in a throwaway worktree; return (before, after) contents and the
    diff git renders for the change it actually made.

    A model's hunk headers can name the wrong lines and ``git apply`` still applies the hunk by its
    context, so the rendered diff (real line numbers from the real file) is what gets stored,
    digested, verified, approved and shown.
    """

    out: dict[str, tuple[str | None, str]] = {}
    with worktree(repo, sha) as wt:
        before = {p: (wt / p).read_text(encoding="utf-8") if (wt / p).is_file() else None for p in rel_paths}
        apply_in_worktree(wt, diff)
        for p in rel_paths:
            out[p] = (before[p], (wt / p).read_text(encoding="utf-8"))
        try:
            _git(wt, "add", "--", *rel_paths)
            rendered = _git(wt, "-c", "core.quotepath=off", "diff", "--cached", "--no-color", "--no-ext-diff",
                            "--no-renames", "--src-prefix=a/", "--dst-prefix=b/", "-U3", "--", *rel_paths)
        except GitError as exc:
            raise PatchConflict(f"cannot render the applied change: {exc}") from exc
    return out, rendered
