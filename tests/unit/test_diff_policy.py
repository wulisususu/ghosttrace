# SPDX-License-Identifier: Apache-2.0
# Provenance: original
from __future__ import annotations

from pathlib import Path

import pytest

from ghosttrace.repair.diff import DiffError, PatchPolicy, parse_unified_diff, validate_patch

pytestmark = [pytest.mark.security]

GOOD = """diff --git a/src/app/repo.py b/src/app/repo.py
--- a/src/app/repo.py
+++ b/src/app/repo.py
@@ -1,3 +1,3 @@
 def view(row):
-    return row["shipping_status"]
+    return row["tracking_status"]
 # end
"""


@pytest.fixture()
def policy(tmp_path: Path) -> PatchPolicy:
    (tmp_path / "src/app").mkdir(parents=True)
    (tmp_path / "src/app/repo.py").write_text('def view(row):\n    return row["shipping_status"]\n# end\n')
    (tmp_path / "pyproject.toml").write_text("[project]\n")
    (tmp_path / "secret").mkdir()
    (tmp_path / "secret/x.py").write_text("x = 1\n")
    return PatchPolicy(code_root=tmp_path, allowed_paths=["src/app/"], allow_new_files=["tests/"])


def test_valid_patch(policy) -> None:
    files, violations = validate_patch(GOOD, policy)
    assert violations == [] and files[0].additions == 1 and files[0].deletions == 1


@pytest.mark.parametrize("diff, expected", [
    ("diff --git a/src/app/repo.py b/src/app/repo.py\ndeleted file mode 100644\n--- a/src/app/repo.py\n+++ /dev/null\n@@ -1,1 +0,0 @@\n-x\n", "deletion"),
    ("diff --git a/src/app/repo.py b/src/app/new.py\nsimilarity index 90%\nrename from src/app/repo.py\nrename to src/app/new.py\n", "rename"),
    ("diff --git a/src/app/a.bin b/src/app/a.bin\nBinary files a/src/app/a.bin and b/src/app/a.bin differ\n", "binary"),
    ("diff --git a/src/app/repo.py b/src/app/repo.py\nold mode 100644\nnew mode 100755\n", "mode"),
    (GOOD.replace("src/app/repo.py", "pyproject.toml"), "outside"),
    (GOOD.replace("src/app/repo.py", "secret/x.py"), "outside"),
    (GOOD.replace("src/app/repo.py", "../etc/passwd"), "inside the repository"),
    ("--- /dev/null\n+++ b/src/app/evil.py\n@@ -0,0 +1,1 @@\n+import os\n", "new files"),
])
def test_forbidden_patches(policy, diff, expected) -> None:
    _, violations = validate_patch(diff, policy)
    assert violations and any(expected in v for v in violations), violations


def test_size_limits(policy) -> None:
    body = "".join(f"+line {i}\n" for i in range(100))
    big = f"--- a/src/app/repo.py\n+++ b/src/app/repo.py\n@@ -1,0 +1,100 @@\n{body}"
    _, violations = validate_patch(big, policy)
    assert any("changes 100 lines" in v for v in violations)


def test_malformed_hunk_rejected() -> None:
    with pytest.raises(DiffError):
        parse_unified_diff("--- a/x\n+++ b/x\n@@ -1,2 +1,2 @@\n-a\n")


def test_model_preamble_is_ignored_but_never_applied(policy) -> None:
    files, violations = validate_patch("Here is the fix:\n" + GOOD, policy)
    assert violations == [] and len(files) == 1


# ------------------------------------------------------------------ path-segment scope (no prefix matching)
@pytest.mark.parametrize("path, entries, allowed", [
    ("src/service/x.py", ["src/service"], True),
    ("src/service/x.py", ["src/service/"], True),
    ("src/service_evil.py", ["src/service"], False),          # the reported prefix bypass
    ("src/serviceX/x.py", ["src/service/"], False),
    ("src/service", ["src/service"], True),                   # an entry may name one file
    ("deploy/lab.env", ["deploy/lab.env"], True),
    ("deploy/lab.env.bak", ["deploy/lab.env"], False),
    ("src/app/repo.py", ["./src/app"], True),
    ("src/app/../../etc/passwd", ["src/app"], False),
    ("/src/app/repo.py", ["src/app"], False),
    ("src/app/repo.py", [""], False),                          # empty / whole-repo / wildcard entries grant nothing
    ("src/app/repo.py", ["."], False),
    ("src/app/repo.py", ["src/*"], False),
    ("src/app/repo.py", ["/src/app"], False),
])
def test_path_in_scope_compares_whole_segments(path: str, entries: list[str], allowed: bool) -> None:
    from ghosttrace.repair.diff import path_in_scope

    assert path_in_scope(path, entries) is allowed


def test_prefix_sibling_file_is_outside_allowed_paths(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src/service_evil.py").write_text('def view(row):\n    return row["shipping_status"]\n# end\n')
    policy = PatchPolicy(code_root=tmp_path, allowed_paths=["src/service"], allow_new_files=["tests"])
    _, violations = validate_patch(GOOD.replace("src/app/repo.py", "src/service_evil.py"), policy)
    assert any("outside the target's allowed paths" in v for v in violations)
    new_file = ("diff --git a/tests_evil.py b/tests_evil.py\nnew file mode 100644\n--- /dev/null\n+++ b/tests_evil.py\n"
                "@@ -0,0 +1,1 @@\n+x = 1\n")
    _, violations = validate_patch(new_file, policy)
    assert any("new files are only allowed" in v for v in violations)
