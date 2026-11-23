# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Spec console-approval-clarity, requirement 4.2: git's rendering must match the submitted change."""

from __future__ import annotations

from ghosttrace.repair.diff import parse_unified_diff
from ghosttrace.repair.generator import _rendered_mismatch, canonicalization

SUBMITTED = """--- a/app.py
+++ b/app.py
@@ -10,3 +10,3 @@
 a
-b
+c
 d
"""
RENDERED = """diff --git a/app.py b/app.py
index 1111111..2222222 100644
--- a/app.py
+++ b/app.py
@@ -12,3 +12,3 @@ def f():
 a
-b
+c
 d
"""


def test_same_change_with_other_line_numbers_is_accepted_and_the_correction_recorded() -> None:
    assert _rendered_mismatch(parse_unified_diff(SUBMITTED), RENDERED) is None
    c = canonicalization(SUBMITTED, RENDERED)
    assert c["changed"] is True and c["corrected_hunks"] == [{"file": "app.py", "submitted_old_start": 10,
                                                               "actual_old_start": 12}]


def test_a_rendering_with_other_counts_is_refused() -> None:
    more = RENDERED.replace("+c\n", "+c\n+e\n").replace("@@ -12,3 +12,3 @@", "@@ -12,3 +12,4 @@")
    assert "submitted" in (_rendered_mismatch(parse_unified_diff(SUBMITTED), more) or "")


def test_another_file_or_an_unreadable_rendering_is_refused() -> None:
    assert _rendered_mismatch(parse_unified_diff(SUBMITTED), RENDERED.replace("app.py", "other.py")) is not None
    assert _rendered_mismatch(parse_unified_diff(SUBMITTED), "not a diff") is not None
