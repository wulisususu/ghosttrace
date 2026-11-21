# Design — Causal evidence for LLM root-cause hypotheses

## Context data (`rca/context.py`)
`RCAContext` gains:
- `failure_evidence_ids: set[str]` — cited events whose type is in `FAILURE_EVENT_TYPES`
  (`http.request.failed`, `http.unavailable`, `exception.recorded`, `tool.failed`, `task.failed`,
  `model.failed`, `container.exit`, `container.oom`, `container.cgroup_oom`, `kernel.oom_kill`,
  `dependency.connection_refused`, `security.tool_blocked`, `agent.tool_loop`).
- `failure_frames: list[FailureFrame]` — every frame of every cited `exception.recorded` event,
  mapped to a repository path with `runtime_path_candidates` + `resolve_authorized_file`
  (unmappable / library frames dropped). `FailureFrame(file, line, function, evidence_id, depth)`;
  `depth` counts application frames up from the raising frame (traceback order is outermost first).

Built from the same evidence rows already loaded; no new queries beyond the events.

## Validation (`rca/validator.py`), applied after the existing checks
1. R4: `failure_evidence_ids and not (supporting ∩ failure_evidence_ids)` → reject.
2. For a location whose file ends in `.py` and resolves to an authorized file:
   - R3: no line and no function → reject; line + function → the innermost `def` (AST,
     `lineno..end_lineno`) containing the line must be named `function` (qualified names compare on the
     last component).
   - R2: `failure_frames` empty → reject.
   - R1: `on_failing_path(loc, frames, spans)`: the nearest-to-failure frame on the same file with equal
     line, or same innermost function span, or equal function name.
   - R1a: that frame's `depth` must be ≤ `MAX_CAUSAL_DEPTH` (1).
3. Unparseable source (syntax error) → reject (cannot be checked).

`ValidationResult` keeps reasons; a note records the matching frame (`matches failing frame f:l in fn`).

## Agreement (`rca/service.py`)
`agrees_with_rules` iff an accepted hypothesis is on the failing path of the rules' top location
(same file and same function span / line), reusing `on_failing_path`.

## Tests
- Unit (`tests/unit/test_rca_causal.py`): frame matching (line, span, function), off-path line in the
  same file, a different in-scope file (the `lab_fault.py:56` shape, with neutral names), no frames,
  imprecise location, function/line mismatch, peripheral-only evidence, config files exempt,
  runtime-path frames, syntax errors.
- Integration: an RCA run with a fake model returning one on-path and two off-path hypotheses —
  exactly one accepted, agreement `agrees_with_rules`; existing RCA integration tests unchanged.
