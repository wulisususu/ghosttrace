# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Runtime-path mapping in the RCA validator (RL-15 trial 4, 2026-11-20).

The model cited ``/app/src/.../repository.py``. The validator now maps container paths with the
same rule the diagnosis engine applies to stack frames; the mapped path must still be in scope
and a real file, so nothing outside the allowed paths becomes acceptable.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from ghosttrace.db.models import Target
from ghosttrace.rca.context import FailureFrame, RCAContext
from ghosttrace.rca.validator import LLMCodeLocation, LLMHypothesis, validate

ALLOWED = ["src/support_target/order_api"]
EVIDENCE = "e1"


@pytest.fixture()
def target(tmp_path: Path) -> Target:
    src = tmp_path / "src" / "support_target" / "order_api"
    src.mkdir(parents=True)
    # Valid Python: one function spanning lines 1-100, so the failing frame at line 79 is inside it.
    body = "\n".join(f"    v{n} = {n}" for n in range(2, 101))
    (src / "repository.py").write_text("def build_order_view():\n" + body + "\n", encoding="utf-8")
    (tmp_path / "secrets.py").write_text("x = 1\n", encoding="utf-8")
    return Target(name="t", code_ref=str(tmp_path), allowed_paths=ALLOWED)


def ctx() -> RCAContext:
    # The recorded failing stack: repository.py:79 (the causal check needs the location on this path).
    frame = FailureFrame(file="src/support_target/order_api/repository.py", line=79, function="build_order_view",
                         evidence_id=EVIDENCE)
    return RCAContext(incident_id="i", allowed_paths=ALLOWED, evidence_ids={EVIDENCE}, window=("a", "b"), text="",
                      failure_evidence_ids={EVIDENCE}, failure_frames=[frame])


def hyp(file: str, line: int = 79) -> LLMHypothesis:
    return LLMHypothesis(summary="reads a column that does not exist", category="application.code_exception",
                         code_location=LLMCodeLocation(file=file, line=line), supporting_evidence_ids=[EVIDENCE])


def test_container_path_is_mapped_and_accepted(target: Target) -> None:
    v = validate(hyp("/app/src/support_target/order_api/repository.py"), ctx(), target, "application.code_exception")
    assert v.accepted and v.reasons == []
    assert v.hypothesis.code_location.file == "src/support_target/order_api/repository.py"
    assert v.notes and "mapped to repository path" in v.notes[0]


@pytest.mark.parametrize("path", ["/app/secrets.py", "/etc/passwd", "/app/src/support_target/order_api/missing.py",
                                  "/app/src/support_target/order_api_evil/repository.py",
                                  "/app/src/support_target/order_api/../../../secrets.py"])
def test_mapping_never_widens_scope(target: Target, path: str) -> None:
    v = validate(hyp(path), ctx(), target, "application.code_exception")
    assert not v.accepted and v.notes == []
    assert v.hypothesis.code_location.file == path


def test_mapped_path_still_checks_line(target: Target) -> None:
    v = validate(hyp("/app/src/support_target/order_api/repository.py", line=500), ctx(), target, None)
    assert not v.accepted and any("beyond the end" in r for r in v.reasons)


def test_relative_paths_unchanged(target: Target) -> None:
    v = validate(hyp("src/support_target/order_api/repository.py"), ctx(), target, "application.code_exception")
    assert v.accepted and not any("mapped to repository path" in n for n in v.notes)
