# Requirements Document — MCP recovery evidence (GT-F002 run 1 follow-up)

> Written in a Claude Code session on 2026-11-23 **before** the implementation, from the owner's
> eight-point instruction after GT-F002 run 1 (NOT_COMPLETED, `docs/evidence/lab-2026-11-23/mcp-1-outcome.json`
> on the evidence branch). `tasks.md` is updated as tasks are done.

## Introduction

GT-F002 run 1 showed three gaps. The owner applied a correct config patch in time, and the apply saga reached `business_recovered`. The incident still never resolved:

1. **The runner proves only one tool.** The lab acceptance replays only the reproduction manifest's
   tool (`track_shipping`, the first failure of the incident's first trace). The third fault chat failed on
   `get_order`. Its R11 alert waits for a `get_order` success, and nothing after the apply produced one.
2. **Support-agent R3 alerts can never close.** The agent reports `tool.failed`, but it never reports a
   tool success. The vendored LayerTrace R3 recovery waits for `tool.succeeded` on the same resource. Even
   if it got one, it would close every R3 of that instance on *any* tool's success, not the tool that failed.
3. **The driver depended on the operator agent.** `finish` had to be started by hand after the owner
   applied. It was not started before the TTL. A chat after the restore would hit the restored lab and
   prove nothing about the patch.

The Incident Recovery Gate (vendored `evaluate_recovery`: alerts resolved, 60 s stable window, sources
fresh, then the GhostTrace business-success condition) is **not** relaxed. No GhostTrace code may name
GT-F002, its tools, its port or its file.

## Requirements

### Requirement 1 — The lab acceptance proves every failed tool operation of the incident

1.1 When an apply is dispatched, the server collects the distinct MCP tool operations named by the
    source events of **all** alerts of the patch's incident (primary and correlated), in order of first failure.
1.2 Each collected tool is replayed against the deployed lab and judged on its own: route `mcp:<tool>`,
    exit 0, no error class, for every run.
1.3 `business_recovered` requires the verification test, the frozen regression suite and **every
    replayed tool** to pass. The stage reports per-tool results.
1.4 A tool that failed but may not be replayed (Requirement 2) is reported as `unproven` with its
    reason, never as recovered. Its alerts stay open until real traffic proves it, so the gate decides.

### Requirement 2 — Only authorized, read-only, idempotent tool calls are replayed automatically

2.1 The tool must be registered in the target's tool policy (Aegis registry format), with `risk: read`,
    `transport: mcp`, `confirm: false`, and an AI Aegis permission-engine verdict (A3,
    `evaluate_tool_call`) of allow.
2.2 The registry entry must declare `ghosttrace.recovery_probe` with `idempotent: true` and
    `side_effects: none`, plus the probe arguments: seeded fictional lab data, owner-controlled, and never
    taken from telemetry. Anything else is `unproven`.
2.3 Write, admin, confirm-required, unregistered and blocked tools are never replayed.
2.4 Limits: at most 5 tools per apply, at most 3 runs per tool, and 60 s per run (the existing sandbox limit).
    The runner re-validates every call (`McpToolCallSpec`) and refuses more than the limits.

### Requirement 3 — Agent-side tool recovery needs linked evidence for the same tool

3.1 The support agent reports `tool.succeeded` (tool name, trace and task ids, no arguments or results)
    when an MCP tool returns without error, symmetric to `tool.failed`.
3.2 A primary R3 alert, whose source event names a tool, resolves only on a `tool.succeeded` for the
    **same service and same tool**, after the alert started, **and** a 2xx server span naming the same tool
    in the **same trace** (the MCP server's side of the call). A success of another tool, a `/chat`
    response, or a health check never resolves it.
3.3 R3 alerts whose source names no tool are never resolved from tool events (fail closed).
3.4 The vendored LayerTrace recovery code stays unchanged, and its upstream tests still pass.
    GhostTrace stops feeding it the tool-success event types, so the resource-wide R3 rule cannot fire on
    another tool's success (ADR-0017).

### Requirement 4 — Per-operation alert recovery is kept and covered

4.1 GT recovery rules (R10/R11/R12) keep closing an alert only on a 2xx/3xx server span of the alert's own
    operation and service (R9). One tool's success never closes another tool's alert.
4.1a (2026-11-24, run 3) This holds at every level. A correlated (child) alert is never resolved with its
    primary; it resolves only on a success of its own failed operation and service. A child with no
    business recovery rule, or whose source names no operation, stays firing (fail closed).
4.1b The lab driver's strict check 7 covers every alert raised during the run, primary and correlated, in
    the main incident and in any other incident. Each alert is checked against its stored recovery event:
    the same operation and service, a successful server span or a linked tool success, closed at the
    event's time, after this run's apply.
4.2 The GT-F001 recovery behaviour (route-scoped R10 recovery, `/health` never closes) is unchanged,
    with regression tests.

### Requirement 5 — The driver collects business evidence before the TTL, or says it couldn't

5.1 `mcp-prepare` / `ai-prepare` keep waiting after `awaiting_approval` for the owner's apply in the same
    background process. `finish` then runs right away, with no operator step in between. A separate
    `finish` call still works.
5.2 Every post-apply check runs only while the experiment is `running` and before its deadline. The chat or
    probe is bracketed by experiment reads before and after. If the experiment is no longer running, the check
    is `NOT_RUN` with the reason, and a restored lab's answer is never recorded as the patch's effect.
5.3 The wait for the owner and for resolution ends at the deadline minus a margin. Then the run is
    recorded `NOT_COMPLETED` with what was and was not observed.
5.4 The strict MCP checks judge every failed tool (not only the manifest's tool) for check 7.

### Requirement 6 — Tests

6.1 Unit tests: probe selection (policy and Aegis gates, limits, no telemetry arguments), runner
    multi-tool verdict, agent `tool.succeeded`, R3 linked recovery (same tool + same-trace span; other
    tool, no span, other trace, `/chat` only → stays firing).
6.2 Integration tests: dispatch spec carries every failed tool; incident with two failed tools resolves
    only after both succeed.
6.3 Regression: the existing GT-F001 recovery tests and the vendored LayerTrace tests pass unchanged.
