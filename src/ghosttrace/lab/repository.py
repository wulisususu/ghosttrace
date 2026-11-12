# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Authorized lab repository (ADR-0006).

A separate git repository holding the support target's source. Fault
injection, patch worktrees and apply-to-lab commits only ever touch this
repository; GhostTrace's own tree is never a patch target. The fault catalogue
(``faults/``, which contains acceptance oracles) is excluded so neither the RCA
nor the patch generator can read it.

Git is invoked with argument lists (no shell), hooks disabled and a fixed
identity.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

# faults/ (with the expected.yaml oracle) and drills/ are trusted catalogue material, never lab-repository
# content: nothing in them may reach a model context, a patch baseline or a lab image.
EXCLUDE_DIRS = {"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", "var", "faults", "drills", ".venv",
                "node_modules"}
EXCLUDE_SUFFIXES = {".pyc", ".pyo", ".sqlite3", ".db"}
GIT_BIN = shutil.which("git") or "/usr/bin/git"
# core.autocrlf=false: the lab repository stores exactly the bytes GhostTrace wrote, whatever the
# host's git configuration, so diffs, trailers and file lists compare equal on every host.
GIT_IDENTITY = ["-c", "user.name=GhostTrace Lab", "-c", "user.email=lab@ghosttrace.invalid",
                "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false"]


class GitError(RuntimeError):
    pass


def _git(repo: Path, *args: str, input_text: str | None = None, check: bool = True) -> str:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["GIT_TERMINAL_PROMPT"] = "0"
    # Bytes, not text mode: text-mode pipes translate "\n" to "\r\n" on Windows and corrupt patches.
    result = subprocess.run(  # noqa: S603 - fixed argv, no shell
        [GIT_BIN, *GIT_IDENTITY, *args], cwd=repo, input=input_text.encode("utf-8") if input_text is not None else None,
        capture_output=True, env=env, timeout=60, check=False,
    )
    stdout = result.stdout.decode("utf-8", errors="replace")
    if check and result.returncode != 0:
        stderr = result.stderr.decode("utf-8", errors="replace")
        raise GitError(f"git {args[0]} failed: {stderr.strip()[:500]}")
    return stdout


def commit_message(subject: str, trailers: dict[str, str]) -> str:
    """Commit message with git trailers (``Key: value`` lines after a blank line)."""

    return subject + ("\n\n" + "\n".join(f"{k}: {v}" for k, v in trailers.items()) if trailers else "") + "\n"


@dataclass(frozen=True)
class LabRepo:
    path: Path

    def head(self) -> str:
        return _git(self.path, "rev-parse", "HEAD").strip()

    def show(self, sha: str, rel_path: str) -> str:
        return _git(self.path, "show", f"{sha}:{rel_path}")

    def ls_files(self, sha: str = "HEAD") -> list[str]:
        return [line for line in _git(self.path, "ls-tree", "-r", "--name-only", sha).splitlines() if line]

    def regular_files(self, sha: str = "HEAD") -> set[str]:
        """Paths of regular blobs (mode 100644/100755) at ``sha``; symlinks and submodules excluded."""

        out: set[str] = set()
        for record in _git(self.path, "ls-tree", "-r", "-z", sha).split("\0"):
            meta, sep, path = record.partition("\t")
            if sep and meta.split(" ", 1)[0] in ("100644", "100755"):
                out.add(path)
        return out

    def check_patch(self, patch: str) -> None:
        _git(self.path, "apply", "--check", "--index", "-", input_text=patch)

    def commit_patch(self, patch: str, message: str) -> str:
        self.check_patch(patch)
        _git(self.path, "apply", "--index", "-", input_text=patch)
        _git(self.path, "commit", "-q", "-F", "-", input_text=message)
        return self.head()

    def restore_tree(self, sha: str, message: str) -> str:
        """Make the working tree equal to ``sha`` with a new commit (history is kept)."""

        _git(self.path, "read-tree", "-u", "--reset", sha)
        status = _git(self.path, "status", "--porcelain")
        if status.strip():
            _git(self.path, "commit", "-q", "-F", "-", input_text=message)
        return self.head()

    def parents(self, sha: str) -> list[str]:
        return _git(self.path, "rev-list", "--parents", "-n", "1", sha).split()[1:]

    def trailers(self, sha: str) -> dict[str, str]:
        """Trailers of a commit message (last ``Key: value`` block), as git parses them."""

        out = _git(self.path, "show", "-s", "--format=%(trailers:only,unfold)", sha)
        pairs = (line.split(":", 1) for line in out.splitlines() if ":" in line)
        return {key.strip(): value.strip() for key, value in pairs}

    def changed_files(self, older: str, newer: str) -> set[str]:
        return {p for p in _git(self.path, "diff", "--name-only", "-z", older, newer).split("\0") if p}

    def commits_with_trailer(self, key: str, value: str, rev: str = "HEAD") -> list[str]:
        """Commits reachable from ``rev`` whose message carries ``key: value`` (newest first)."""

        out = _git(self.path, "log", "--format=%H", "--fixed-strings", f"--grep={key}: {value}", rev)
        return [sha for sha in out.split() if self.trailers(sha).get(key) == value]

    def tree(self, sha: str) -> str:
        return _git(self.path, "rev-parse", f"{sha}^{{tree}}").strip()

    def dirty_paths(self) -> set[str]:
        """Tracked paths with staged or unstaged changes (untracked files are ignored)."""

        out: set[str] = set()
        records = iter(_git(self.path, "status", "--porcelain", "-z", "--untracked-files=no").split("\0"))
        for record in records:
            if len(record) < 4:
                continue
            out.add(record[3:])
            if record[0] in "RC":  # rename/copy: the next record is the original path
                out.add(next(records, ""))
        return {p for p in out if p}

    def reset_to_head(self) -> None:
        """Discard staged and unstaged changes to tracked files (lab repository only)."""

        _git(self.path, "read-tree", "-u", "--reset", "HEAD")

    def add_worktree(self, sha: str, dest: Path) -> Path:
        dest.parent.mkdir(parents=True, exist_ok=True)
        _git(self.path, "worktree", "add", "--detach", str(dest), sha)
        return dest

    def remove_worktree(self, dest: Path) -> None:
        _git(self.path, "worktree", "remove", "--force", str(dest), check=False)
        if dest.exists():
            shutil.rmtree(dest, ignore_errors=True)
        _git(self.path, "worktree", "prune", check=False)

    def is_ancestor(self, older: str, newer: str) -> bool:
        result = subprocess.run(  # noqa: S603
            [GIT_BIN, "merge-base", "--is-ancestor", older, newer], cwd=self.path, capture_output=True, check=False,
        )
        return result.returncode == 0


def _copy_tree(source: Path, dest: Path) -> None:
    for item in source.iterdir():
        if item.name in EXCLUDE_DIRS or item.suffix in EXCLUDE_SUFFIXES or item.name.startswith(".") and item.name not in {".gitignore"}:
            continue
        target = dest / item.name
        if item.is_dir() and not item.is_symlink():
            target.mkdir(exist_ok=True)
            _copy_tree(item, target)
        elif item.is_file() and not item.is_symlink():
            shutil.copy2(item, target)


def init_lab_repo(source: Path, repo_path: Path) -> LabRepo:
    """Create (once) the lab repository from the target source. Idempotent."""

    if (repo_path / ".git").exists():
        return LabRepo(repo_path)
    repo_path.mkdir(parents=True, exist_ok=True)
    _copy_tree(source, repo_path)
    _git(repo_path, "init", "-q", "-b", "main")
    _git(repo_path, "add", "-A")
    _git(repo_path, "commit", "-q", "-m", "lab baseline: support target")
    return LabRepo(repo_path)
