# Design — MCP recovery evidence

## Server: what the lab acceptance must prove (`repair/recovery_probes.py`, `approval/lab_apply.py`)

- **`failed_tools(session, incident)`:** all alerts with the incident's fingerprint → `failed_operation` (source event) → distinct `(service, tool)`, by first failure.
- **`plan_recovery(policy, tools, identity)`** has these rules:
  - **One probe per tool.** `failed_on` records every service whose alerts name the tool.
  - **Refusal reasons:** unregistered; `risk` ≠ read; `transport` ≠ mcp; confirm; AI Aegis `evaluate_tool_call` (A3) ≠ allow; no `recovery_probe`; not `idempotent: true` with `side_effects: none`; no arguments; more than 5.
  - **Arguments** = `recovery_probe.arguments` + `customer_key` = target `repro_identity`, validated as `McpToolCallSpec`.
- **`_acceptance_spec`** adds `recovery` (`RecoveryCalls`: calls ≤ 5, unproven ≤ 50, failed_on). If the policy is unreadable, nothing is replayed and everything is unproven.

## Runner: one verdict per tool (`runner/executors/docker.py`)

- **`recovery_calls(recovery, primary)`** re-validates every call. More than 5 is refused, not truncated. The reproduction's own tool and duplicates are skipped.
- **`_lab_business`** runs these checks:
  - the verification test and the frozen regression suite;
  - reproduction replays;
  - every extra tool, `per_run` = min(replay_runs, 3) times, within a 300 s budget.
- **`tool_verdict`:** every run has exit 0, route `mcp:<tool>`, and no error class. Zero runs is not ok.
- **Stage detail** has `tools` (verdicts) and `unproven`. The stage is ok only if every replayed tool is ok.

## Detection: tool-scoped R3 (`incidents/detection.py`, ADR-0017)

- **Vendored function:** `process_event_recoveries` gets every event except `tool.succeeded|completed|recovered`.
- **Span loop:** the R9 span loop now includes R3 (`SPAN_RECOVERY_RULES`). It needs the same service and the same tool/route, on a 2xx/3xx server span.
- **`process_tool_recoveries`:**
  - It runs for every trace in the batch that has a tool success or a tool server span.
  - It loads that trace's stored tool successes and 2xx server spans with a tool name.
  - For each success whose tool has a served span, it resolves firing primary R3 alerts whose failed operation is `(success.service, tool, T)`.
  - Annotations: `recovery_trace_id`, `recovery_linked_span_event_id`, `recovery_linked_service`.
- **Incident API:** every alert carries `failed_service` / `failed_operation`.

## Target agent

`build_tools(..., on_tool_success=)` is called after a tool returns without error. `SupportAgentRuntime._on_tool_success` emits `tool.succeeded {tool_name}` in the task's trace.

## Driver (`scripts/lab/driver.py`)

- **`awaiting()` → `finish(r)` in the same process** (`--no-wait` restores the old stop).
- **`bounded_wait`** waits for the owner's apply, the saga, and resolution. It ends `DEADLINE_MARGIN` (90 s) before the TTL and records a `deadline` step.
- **`live_check`:**
  - It runs `after_apply` / `after_chat` only while the experiment is `running` with no restore requested, and before its deadline.
  - It brackets each check with experiment reads and records `live_patch`.
  - Otherwise the step is `NOT_RUN` with the reason.
- **`incomplete()`:** restores if still running and records `NOT_COMPLETED` (never PASS).
- **Strict MCP check 6:** every per-tool verdict ok, and the agent chat on the live patched lab before the restore.
- **Strict MCP check 7:** each primary alert's `recovery_operation` equals its own `failed_operation`.
