# Requirements — Causal evidence for LLM root-cause hypotheses (P0-2)

> Written in a Claude Code session on 2026-11-21 **before** the implementation, at the
> owner's request: "分析并修复错误根因被接受的问题，引入更严格的因果证据判断，不使用针对 GT-F001 的硬编码".
> Branch `feat/rca-causal-evidence` (based on `fix/llm-rca-empty-output`).

## Problem (observed on the lab host, not hypothetical)

In the real RCA trials of 2026-11-20 (`docs/evidence/lab-2026-11-20/`), the validator accepted
hypotheses that were in scope and pointed at existing lines but were not the cause:

- `src/support_target/order_api/lab_fault.py:56` was accepted in `rca-llm-2` and in 2 of 5
  `rca-v3` trials, next to the correct `repository.py:79`. `lab_fault.py` never appears on the
  failing call stack.
- `repository.py:65` was accepted in the same trial; "agreement with rules" compared the file only.

The validator (`rca/validator.py`) checked that evidence ids exist, the path is authorized, the line
exists and the category does not contradict the rules. None of these checks connects the claimed
location to the observed failure.

## Requirements

### R1 — The claimed location must be on the failing call path
WHEN the incident's evidence contains recorded stack frames, a hypothesis that names a Python source
location SHALL be accepted only if that location matches a frame of the failing stack: same
repository file and (same line, or a line inside the function that contains the frame's line, or the
same function name). Runtime paths in frames are mapped with the existing scope rule.

### R1a — Only the point of failure, not every frame on the stack
Found while implementing R1: `lab_fault.py:56` is `await self.app(scope, receive, send)` in the fault
middleware — it *is* on the failing stack, as an outer frame that only passes the call on. A matching
frame SHALL therefore be the raising application frame (depth 0) or its direct application caller
(depth 1); outer frames (depth ≥ 2) are rejected as root causes. A hypothesis whose real cause sits
further up is left to the rules (fail closed), never accepted on plausibility.

### R2 — No stack, no Python root cause
WHEN the evidence holds no stack frames, a hypothesis naming a Python source location SHALL be rejected
("no stack evidence connects this location to the failure"). Non-Python locations (configuration
files) are not subject to the frame rule.

### R3 — A location must be precise and self-consistent
A Python location SHALL name a line or a function. WHEN it names both, the function that contains the
line in the authorized file SHALL have that name.

### R4 — The observed failure must be cited
WHEN the incident has failure evidence (failed request, recorded exception, failed tool/task/model
call, container exit/OOM, connection refused, blocked tool, tool loop), the hypothesis' supporting
evidence SHALL include at least one of those items; citing only peripheral evidence is rejected.

### R5 — Agreement means the same place, not the same file
"agrees_with_rules" SHALL require an accepted hypothesis on the same file and on the failing path of
the rules' location (same function span or line), not merely the same file.

### R6 — Generic, testable, fail closed
No fault-, file- or function-specific constants. Every rejection carries a reason. Existing accepted
cases that satisfy R1–R5 stay accepted (regression tests); the trial cases above become rejections
(failure-path tests built from the recorded evidence shapes).

## Out of scope
Changing prompts or the model; patch generation from LLM hypotheses (separate spec, P0-1).
