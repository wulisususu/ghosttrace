# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Causal evidence for LLM root-cause hypotheses (spec ``rca-causal-evidence``).

Built from the shapes seen in the real RCA trials of 2026-11-20 (``docs/evidence/lab-2026-11-20/``),
with neutral names so nothing here encodes a particular fault: the correct frame location was
accepted, but so were an in-scope line in a module the failing request never executed and an
off-path line in the right file.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from ghosttrace.rca.context import FAILURE_EVENT_TYPES, FailureFrame, RCAContext, map_failure_frames
from ghosttrace.rca.validator import (
    LLMCodeLocation,
    LLMHypothesis,
    enclosing_function,
    function_spans,
    same_place,
    validate,
)

SCOPE = ["src/shop"]
FAIL_EV, EXC_EV, PERIPHERAL_EV = "ev-http-500", "ev-exception", "ev-latency"

HANDLER = '''\
import json


def helper(value):
    return value * 2


class Store:
    def load(self, key):
        data = {"a": 1}
        return data[key]


def build_view(row):
    total = helper(row["count"])
    status = row["shipping"]
    return {"total": total, "status": status}
'''
MIDDLEWARE = '''\
class PassThrough:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("blocked"):
            return None
        await self.app(scope, receive, send)
'''
ROUTES = '''\
def get_order(row):
    from shop.views import build_view
    return build_view(row)
'''
OTHER = '''\
def toggle(flag):
    if flag:
        return "on"
    return "off"
'''


@pytest.fixture()
def target(tmp_path: Path) -> SimpleNamespace:
    (tmp_path / "src/shop").mkdir(parents=True)
    (tmp_path / "src/shop/views.py").write_text(HANDLER, encoding="utf-8")
    (tmp_path / "src/shop/switches.py").write_text(OTHER, encoding="utf-8")
    (tmp_path / "src/shop/middleware.py").write_text(MIDDLEWARE, encoding="utf-8")
    (tmp_path / "src/shop/routes.py").write_text(ROUTES, encoding="utf-8")
    (tmp_path / "src/shop/broken.py").write_text("def x(:\n    pass\n", encoding="utf-8")
    (tmp_path / "src/shop/settings.env").write_text("PORT=8101\n", encoding="utf-8")
    return SimpleNamespace(name="t", code_ref=str(tmp_path), allowed_paths=list(SCOPE))


# The failing stack: the handler at views.py:16 (``status = row["shipping"]`` in build_view).
FRAMES = [FailureFrame(file="src/shop/views.py", line=16, function="build_view", evidence_id=EXC_EV)]


def ctx(frames: list[FailureFrame] | None = None, failures: set[str] | None = None) -> RCAContext:
    return RCAContext(incident_id="i", allowed_paths=list(SCOPE), evidence_ids={FAIL_EV, EXC_EV, PERIPHERAL_EV},
                      window=("a", "b"), text="", failure_evidence_ids={FAIL_EV, EXC_EV} if failures is None else failures,
                      failure_frames=FRAMES if frames is None else frames)


def hyp(file: str | None, line: int | None = None, function: str | None = None,
        evidence: list[str] | None = None, category: str = "application.code_exception") -> LLMHypothesis:
    return LLMHypothesis(summary="the cause", category=category,
                         code_location=LLMCodeLocation(file=file, line=line, function=function),
                         supporting_evidence_ids=[FAIL_EV, EXC_EV] if evidence is None else evidence)


def check(h: LLMHypothesis, target: SimpleNamespace, context: RCAContext | None = None):  # type: ignore[no-untyped-def]
    return validate(h, context or ctx(), target, "application.code_exception")  # type: ignore[arg-type]


# ------------------------------------------------------------------ accepted: on the failing path
@pytest.mark.parametrize("line, function", [(16, None), (16, "build_view"), (15, "build_view"), (17, None),
                                            (None, "build_view"), (None, "views.build_view")])
def test_locations_on_the_failing_frame_are_accepted(target, line, function) -> None:  # type: ignore[no-untyped-def]
    result = check(hyp("src/shop/views.py", line, function), target)
    assert result.accepted, result.reasons
    assert any("on the failing call path" in n for n in result.notes)


# ------------------------------------------------------------------ rejected: off the path (trial shapes)
def test_in_scope_line_in_a_module_the_request_never_ran_is_rejected(target) -> None:  # type: ignore[no-untyped-def]
    """The ``lab_fault.py:56`` shape: authorized, existing, plausible — and not on the stack."""

    result = check(hyp("src/shop/switches.py", 2, "toggle"), target)
    assert not result.accepted
    assert any("not on the failing call path" in r for r in result.reasons)


@pytest.mark.parametrize("line, function", [(5, "helper"), (11, "load"), (1, None)])
def test_off_path_line_in_the_right_file_is_rejected(target, line, function) -> None:  # type: ignore[no-untyped-def]
    """The ``repository.py:65`` shape: same file as the frame, different function."""

    result = check(hyp("src/shop/views.py", line, function), target)
    assert not result.accepted
    assert any("not on the failing call path" in r for r in result.reasons)


# The full recorded shape: middleware (only passes the call on) -> route -> handler that raises.
STACK = [FailureFrame("src/shop/middleware.py", 8, "__call__", EXC_EV, depth=2),
         FailureFrame("src/shop/routes.py", 3, "get_order", EXC_EV, depth=1),
         FailureFrame("src/shop/views.py", 16, "build_view", EXC_EV, depth=0)]


def test_outer_pass_through_frame_on_the_stack_is_not_a_root_cause(target) -> None:  # type: ignore[no-untyped-def]
    """The real ``lab_fault.py:56`` shape: ``await self.app(...)`` in a middleware IS on the failing stack,
    but it only passes the call on."""

    result = check(hyp("src/shop/middleware.py", 8, "__call__"), target, ctx(frames=STACK))
    assert not result.accepted
    assert any("outer frame on the failing stack" in r for r in result.reasons)
    assert not check(hyp("src/shop/middleware.py", None, "__call__"), target, ctx(frames=STACK)).accepted


def test_raising_frame_and_its_direct_caller_are_accepted(target) -> None:  # type: ignore[no-untyped-def]
    raising = check(hyp("src/shop/views.py", 16, "build_view"), target, ctx(frames=STACK))
    caller = check(hyp("src/shop/routes.py", 3, "get_order"), target, ctx(frames=STACK))
    assert raising.accepted and any("raising frame" in n for n in raising.notes)
    assert caller.accepted and any("direct caller" in n for n in caller.notes)


def test_function_name_alone_must_match_a_frame(target) -> None:  # type: ignore[no-untyped-def]
    assert not check(hyp("src/shop/views.py", None, "helper"), target).accepted


# ------------------------------------------------------------------ precision and consistency
def test_file_only_location_is_rejected(target) -> None:  # type: ignore[no-untyped-def]
    result = check(hyp("src/shop/views.py"), target)
    assert not result.accepted and any("neither a line nor a function" in r for r in result.reasons)


def test_line_and_function_must_agree(target) -> None:  # type: ignore[no-untyped-def]
    result = check(hyp("src/shop/views.py", 16, "helper"), target)
    assert not result.accepted and any("not inside function 'helper'" in r for r in result.reasons)


def test_unparseable_source_cannot_be_accepted(target) -> None:  # type: ignore[no-untyped-def]
    result = check(hyp("src/shop/broken.py", 1), target, ctx(frames=[*FRAMES, FailureFrame("src/shop/broken.py", 1, "x", EXC_EV)]))
    assert not result.accepted and any("cannot be parsed" in r for r in result.reasons)


# ------------------------------------------------------------------ no stack / evidence citation
def test_python_location_without_any_recorded_stack_is_rejected(target) -> None:  # type: ignore[no-untyped-def]
    result = check(hyp("src/shop/views.py", 16, "build_view"), target, ctx(frames=[]))
    assert not result.accepted and any("no recorded stack frames" in r for r in result.reasons)


def test_configuration_locations_are_not_held_to_the_frame_rule(target) -> None:  # type: ignore[no-untyped-def]
    result = validate(hyp("src/shop/settings.env", 1, category="dependency.connection_refused"), ctx(frames=[]),
                      target, "dependency.connection_refused")  # type: ignore[arg-type]
    assert result.accepted, result.reasons


def test_peripheral_evidence_only_is_rejected(target) -> None:  # type: ignore[no-untyped-def]
    result = check(hyp("src/shop/views.py", 16, evidence=[PERIPHERAL_EV]), target)
    assert not result.accepted and any("does not include any observed failure" in r for r in result.reasons)


def test_location_free_hypothesis_still_needs_the_failure_cited(target) -> None:  # type: ignore[no-untyped-def]
    assert check(hyp(None, evidence=[FAIL_EV]), target).accepted
    assert not check(hyp(None, evidence=[PERIPHERAL_EV]), target).accepted


def test_without_failure_evidence_the_citation_rule_does_not_apply(target) -> None:  # type: ignore[no-untyped-def]
    assert check(hyp(None, evidence=[PERIPHERAL_EV]), target, ctx(failures=set())).accepted


# ------------------------------------------------------------------ helpers
def test_function_spans_and_innermost_owner() -> None:
    spans = function_spans(HANDLER)
    assert enclosing_function(spans, 11) == ("load", 9, 11)
    assert enclosing_function(spans, 16) == ("build_view", 14, 17)
    assert enclosing_function(spans, 1) is None


def test_same_place_needs_same_function_not_just_same_file(target) -> None:  # type: ignore[no-untyped-def]
    rule = {"file": "src/shop/views.py", "line": 16, "function": "build_view"}
    assert same_place(LLMCodeLocation(file="src/shop/views.py", line=16), rule, target)  # type: ignore[arg-type]
    assert same_place(LLMCodeLocation(file="src/shop/views.py", line=15), rule, target)  # type: ignore[arg-type]
    assert not same_place(LLMCodeLocation(file="src/shop/views.py", line=5), rule, target)  # type: ignore[arg-type]
    assert not same_place(LLMCodeLocation(file="src/shop/switches.py", line=2), rule, target)  # type: ignore[arg-type]
    assert same_place(LLMCodeLocation(file="src/shop/views.py", function="build_view"), rule, target)  # type: ignore[arg-type]


def test_frames_are_mapped_from_runtime_paths_and_libraries_dropped(target) -> None:  # type: ignore[no-untyped-def]
    events = [SimpleNamespace(id="ev-exception", type="exception.recorded", payload={"stack_frames": [
        {"file": "/usr/lib/python3.12/site-packages/fastapi/routing.py", "line": 300, "function": "run"},
        {"file": "/app/src/shop/views.py", "line": 16, "function": "build_view"},
        {"file": "/app/src/elsewhere/x.py", "line": 3, "function": "y"},
        {"file": "src/shop/views.py", "line": "15", "function": "build_view"},
    ]}), SimpleNamespace(id="ev-http", type="http.request.failed", payload={"stack_frames": [
        {"file": "src/shop/switches.py", "line": 2, "function": "toggle"}]})]
    frames = map_failure_frames(target, events)  # type: ignore[arg-type]
    # Traceback order is outermost first; depth counts application frames up from the raising one.
    assert frames == [FailureFrame("src/shop/views.py", 16, "build_view", "ev-exception", depth=1),
                      FailureFrame("src/shop/views.py", 15, "build_view", "ev-exception", depth=0)]
    assert "exception.recorded" in FAILURE_EVENT_TYPES and "http.request.failed" in FAILURE_EVENT_TYPES
