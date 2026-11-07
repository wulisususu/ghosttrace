# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""R10: unhandled application exception behind an HTTP 5xx on the symptom service."""

from __future__ import annotations

from typing import Any

from ghosttrace.diagnosis.evaluators.base import (
    INFRA_CRASH_TYPES,
    GhostTraceEvaluator,
    at_symptom,
    causal,
    not_applicable,
    trace_of,
)

RULE_ID = "R10"
EVALUATOR_VERSION = "1.0.0"
APP_PATH_MARKERS = ("/src/", "/app/")
LIBRARY_MARKERS = ("site-packages", "dist-packages", "/lib/python", "<frozen")
RELATIVE_APP_PREFIXES = ("src/", "app/", "tests/")


def application_frame(frames: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Deepest frame that belongs to application code (not libraries)."""

    for frame in reversed(frames or []):
        path = str(frame.get("file", ""))
        if not path.endswith(".py") or any(m in path for m in LIBRARY_MARKERS):
            continue  # compiled extensions / libraries are never the repair target
        if path.startswith("/"):
            if any(m in path for m in APP_PATH_MARKERS):
                return frame
        elif path.startswith(RELATIVE_APP_PREFIXES):
            return frame  # relative paths only count when they look like repository paths
    return None


def evaluate_r10(ctx: dict[str, Any]) -> dict[str, Any]:
    failures = [e for e in at_symptom(ctx, "http.request.failed") if (e.get("payload") or {}).get("exception_type")]
    if not failures:
        return not_applicable("HTTP 5xx with a recorded unhandled exception on the symptom service")
    traces = {trace_of(e) for e in failures} - {None}
    exceptions = [e for e in at_symptom(ctx, "exception.recorded") if trace_of(e) in traces]
    supporting = [e["id"] for e in failures] + [e["id"] for e in exceptions]
    missing: list[str] = []
    frames = next((e["payload"].get("stack_frames") for e in exceptions if e["payload"].get("stack_frames")), None)
    frame = application_frame(frames or [])
    if not exceptions:
        missing.append("exception event (type and stack) on the failing server span")
    elif frame is None:
        missing.append("application stack frame (file/line) in the recorded exception")
    upstream = [e for e in causal(ctx, "tool.failed", "task.failed") if trace_of(e) in traces]
    supporting += [e["id"] for e in upstream]
    if not upstream:
        missing.append("same-trace upstream failure (tool/task) confirming customer impact")
    crashes = [e for e in causal(ctx, *INFRA_CRASH_TYPES)]
    contradicting = [e["id"] for e in crashes]
    # Consistency: every exception agrees on type and top application frame.
    signatures = {
        (e["payload"].get("exception_type"),
         (application_frame(e["payload"].get("stack_frames") or []) or {}).get("function"),
         (application_frame(e["payload"].get("stack_frames") or []) or {}).get("line"))
        for e in exceptions
    }
    exc_types = sorted({str(e["payload"].get("exception_type")) for e in failures})
    if frame and upstream and not contradicting and len(signatures) <= 1:
        support = "high"
    elif frame or exceptions:
        support = "medium"
    else:
        support = "low"
    reasons = [f"{len(failures)} HTTP 5xx with unhandled {', '.join(exc_types)} on the symptom service"]
    if frame:
        reasons.append(f"top application frame {frame.get('file')}:{frame.get('line')} in {frame.get('function')}")
    if contradicting:
        reasons.append("container exit/OOM in window could be an alternative cause")
    return {
        "applicable": True, "support_level": support, "supporting": supporting, "contradicting": contradicting,
        "missing": missing,
        "detail": {
            "reasons": reasons, "exception_types": exc_types, "code_location": frame,
            "stack_frames": (frames or [])[-12:], "trace_ids": sorted(traces),
            "http_status": sorted({e["payload"].get("http_status") for e in failures}),
            "routes": sorted({str(e["payload"].get("url_path")) for e in failures}),
        },
    }


class Evaluator(GhostTraceEvaluator):
    rule_id = RULE_ID
    version = EVALUATOR_VERSION
    title = "Application code exception behind HTTP 5xx"
    rule_file = "R10-code-exception.yaml"
    fn = staticmethod(evaluate_r10)


def build() -> Evaluator:
    return Evaluator()
