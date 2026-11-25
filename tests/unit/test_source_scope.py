# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""One source-scope policy for diagnosis, RCA context, LLM validation and patch context.

Regression for the ``startswith`` prefix bypass: scope ``src/service`` must never authorize
``src/service_evil.py``, so its content can never reach a model prompt.
"""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from ghosttrace.security.source_scope import (
    normalize_scope_entry,
    path_in_scope,
    resolve_authorized_file,
    runtime_path_candidates,
)

pytestmark = [pytest.mark.security]

SCOPE = ["src/service"]


@pytest.fixture()
def code_root(tmp_path: Path) -> Path:
    (tmp_path / "src/service").mkdir(parents=True)
    (tmp_path / "src/service/repo.py").write_text("def view(row):\n    return row['x']\n", encoding="utf-8")
    (tmp_path / "src/service_evil.py").write_text("SECRET = 'outside the scope'\n", encoding="utf-8")
    return tmp_path


def _target(root: Path) -> SimpleNamespace:
    return SimpleNamespace(name="t", code_ref=str(root), allowed_paths=list(SCOPE))


@pytest.mark.parametrize("path, allowed", [
    ("src/service/repo.py", True),
    ("src/service_evil.py", False),
    ("src/serviceX/repo.py", False),
    ("src//service/./repo.py", True),
    ("src/service/../service_evil.py", False),
    ("src\\service\\repo.py", False),
    ("C:/src/service/repo.py", False),
    (" src/service/repo.py", False),
    ("", False),
])
def test_path_in_scope_is_segment_wise(path: str, allowed: bool) -> None:
    assert path_in_scope(path, SCOPE) is allowed


@pytest.mark.parametrize("entry", ["", " ", ".", "./", "/src", "src/../x", "src/*", "src\\x", "C:/src"])
def test_scope_entries_that_grant_nothing(entry: str) -> None:
    assert normalize_scope_entry(entry) is None
    assert path_in_scope("src/x.py", [entry]) is False


def test_resolve_requires_scope_and_a_real_regular_file(code_root: Path) -> None:
    assert resolve_authorized_file(code_root, "src/service/repo.py", SCOPE) == (code_root / "src/service/repo.py").resolve()
    assert resolve_authorized_file(code_root, "src/service_evil.py", SCOPE) is None      # prefix sibling
    assert resolve_authorized_file(code_root, "src/service/missing.py", SCOPE) is None   # does not exist
    assert resolve_authorized_file(code_root, "src/service", SCOPE) is None              # a directory
    assert resolve_authorized_file("relative/root", "src/service/repo.py", SCOPE) is None


def test_resolve_rejects_symlink_out_of_scope(code_root: Path) -> None:
    link = code_root / "src/service/link.py"
    try:
        os.symlink(code_root / "src/service_evil.py", link)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are not available on this host")
    assert resolve_authorized_file(code_root, "src/service/link.py", SCOPE) is None


def test_runtime_path_candidates_are_segment_wise() -> None:
    assert list(runtime_path_candidates("/app/src/service/repo.py", SCOPE)) == ["src/service/repo.py"]
    assert list(runtime_path_candidates("C:\\app\\src\\service\\repo.py", SCOPE)) == ["src/service/repo.py"]
    assert list(runtime_path_candidates("/app/src/service_evil.py", SCOPE)) == []


def test_diagnosis_does_not_authorize_prefix_sibling(code_root: Path) -> None:
    from ghosttrace.diagnosis.engine import map_code_location

    target = _target(code_root)
    evil = map_code_location({"file": "/app/src/service_evil.py", "line": 1, "function": "f"}, target)  # type: ignore[arg-type]
    assert evil is not None and evil["authorized"] is False and evil["file"] is None
    good = map_code_location({"file": "/app/src/service/repo.py", "line": 2, "function": "view"}, target)  # type: ignore[arg-type]
    assert good is not None and good["authorized"] is True and good["file"] == "src/service/repo.py"
    missing = map_code_location({"file": "/app/src/service/gone.py", "line": 1}, target)  # type: ignore[arg-type]
    assert missing is not None and missing["authorized"] is False


def test_rca_snippet_never_reads_out_of_scope_file(code_root: Path) -> None:
    from ghosttrace.rca.context import read_snippet

    target = _target(code_root)
    assert read_snippet(target, "src/service_evil.py", 1) is None  # type: ignore[arg-type]
    snippet = read_snippet(target, "src/service/repo.py", 1)  # type: ignore[arg-type]
    assert snippet is not None and "def view" in snippet


def test_llm_hypothesis_outside_scope_is_rejected(code_root: Path) -> None:
    from ghosttrace.rca.context import FailureFrame, RCAContext
    from ghosttrace.rca.validator import LLMHypothesis, validate

    ctx = RCAContext(incident_id="i", allowed_paths=list(SCOPE), evidence_ids={"e1"}, window=("a", "b"), text="",
                     failure_evidence_ids={"e1"},
                     failure_frames=[FailureFrame(file="src/service/repo.py", line=1, function="view", evidence_id="e1")])
    target = _target(code_root)

    def hyp(file: str) -> LLMHypothesis:
        return LLMHypothesis.model_validate({"summary": "a bug", "category": "application.code_exception",
                                             "code_location": {"file": file, "line": 1},
                                             "supporting_evidence_ids": ["e1"]})

    rejected = validate(hyp("src/service_evil.py"), ctx, target, "application.code_exception")  # type: ignore[arg-type]
    assert not rejected.accepted and any("outside the target's allowed paths" in r for r in rejected.reasons)
    missing = validate(hyp("src/service/gone.py"), ctx, target, "application.code_exception")  # type: ignore[arg-type]
    assert not missing.accepted and any("not an existing regular file" in r for r in missing.reasons)
    assert validate(hyp("src/service/repo.py"), ctx, target, "application.code_exception").accepted  # type: ignore[arg-type]


async def test_patch_context_refuses_out_of_scope_location(code_root: Path) -> None:
    from ghosttrace.repair.generator import PatchRefused, _context

    class Repo:
        shown: list[str] = []

        def regular_files(self, sha: str) -> set[str]:
            return {"src/service/repo.py", "src/service_evil.py"}

        def show(self, sha: str, rel: str) -> str:
            self.shown.append(rel)
            return "x = 1\n"

    def diagnosis(file: str) -> SimpleNamespace:
        return SimpleNamespace(assessment="partial", category=None, supporting_evidence_ids=[],
                               hypotheses=[{"summary": "s", "code_location": {"file": file, "line": 1}}])

    repo = Repo()
    target = _target(code_root)
    with pytest.raises(PatchRefused) as exc:
        await _context(None, None, diagnosis("src/service_evil.py"), target, repo, "abc")  # type: ignore[arg-type]
    assert exc.value.code == "unauthorized_location" and repo.shown == []
    with pytest.raises(PatchRefused):
        await _context(None, None, diagnosis("src/service/gone.py"), target, repo, "abc")  # type: ignore[arg-type]
    text, files = await _context(None, None, diagnosis("src/service/repo.py"), target, repo, "abc")  # type: ignore[arg-type]
    assert files == ["src/service/repo.py"] and repo.shown == ["src/service/repo.py"]
