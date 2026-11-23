# ADR-0017: Tool-scoped R3 recovery and multi-tool lab acceptance

- Status: accepted (2026-11-23)
- Spec: `.kiro/specs/mcp-recovery-evidence/`
- Touches upstream behaviour: LayerTrace L13 `event_alerts.process_event_recoveries` (rule R3). The vendored
  file is **not modified**; GhostTrace changes which events it passes in.

## Context

GT-F002 run 1 (2026-11-23, NOT_COMPLETED). The owner applied a correct config patch, and the apply saga reached `business_recovered`. The incident still never resolved:

1. **The lab acceptance replayed only one tool.** It replayed the reproduction manifest's tool (`track_shipping`). The fault chats had also failed on `get_order`. That R11 alert waited for a `get_order` success that nothing produced.
2. **Support-agent R3 alerts could never close.** The agent's task events reach GhostTrace before the batched OTLP spans, so its `tool.failed` raises a primary R3 alert on the support-agent instance. The vendored rule resolves R3 only on `tool.succeeded`/`tool.completed`/`tool.recovered` from the same resource, and the agent never reported a tool success. Ten such alerts had fired since 2026-11-12, and none ever closed.
3. **The vendored rule is resource-wide.** Had the agent reported successes, the vendored rule would have closed *every* R3 of that instance on any tool's success. GhostTrace's R9 rule (console-approval-clarity) already refuses that for R10–R12: another tool, a health check, or `/chat` is not a recovery of the failed operation.

## Decision

1. **Agent reports tool successes.** The target agent emits `tool.succeeded`, symmetric to `tool.failed`. It carries the tool name, task id and trace id, and no arguments or results.
2. **The vendored rule no longer sees tool successes.** GhostTrace passes `process_event_recoveries` every event except the three tool-success types. The vendored rule keeps handling R0/R1/R2/R4 unchanged, and its upstream tests still pass unchanged.
3. **R3 recovers per tool, in two ways:**
   - **Server span (R9 rule).** A 2xx/3xx server span from the same service naming the same tool. This is how a tool server's own R3 recovers.
   - **Linked caller success.** A caller's R3 for tool T needs a `tool.succeeded` for T from the same service, after the alert started, *and* a 2xx/3xx server span naming T in the **same trace**: the tool server's side of the same call. Either half may arrive first, because the pair is looked up in the stored trace.
   - **Fail closed.** R3 alerts whose source names no tool are never resolved from tool events.
4. **Multi-tool lab acceptance.** The apply dispatch collects every tool named by the source events of the incident's alerts, primary and correlated. The runner replays every tool that the target's tool policy marks as safe:
   - **Allowed:** registered tools with `risk: read`, `transport: mcp` and no confirmation, which the AI Aegis permission engine (A3) allows, and which declare `ghosttrace.recovery_probe` with `idempotent: true`, `side_effects: none` and seeded arguments.
   - **Limits:** at most 5 tools and 3 runs per tool, with a 300 s replay budget.
   - **Verdict:** each tool is judged on its own, and `business_recovered` needs all of them. Other failed tools are reported `unproven` and never counted as recovered. Their alerts stay open until real traffic proves them, so the Incident Recovery Gate decides.

## Consequences

- **The gate is unchanged:** vendored `evaluate_recovery`, the 60 s window, fresh sources, and the business-success condition. An incident whose failed tools cannot all be proven stays open.
- **Recovery is linked to the call:** a caller's tool recovery is tied to the server's evidence for that call (same trace). A `/chat` 200 alone, or another tool's success, closes nothing.
- **Probe arguments are owner-controlled data** in `policies/tools.yaml`, never telemetry. No GhostTrace code names a GT-F002 tool.
- **Local tools stay unproven.** A tool without an MCP server side cannot be linked, so its caller's R3 alerts close only on a server span of their own operation.
