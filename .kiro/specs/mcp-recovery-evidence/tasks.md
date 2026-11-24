# Implementation Plan — MCP recovery evidence

> `[x]` = done with the named evidence; `[ ]` = open.

- [x] 1. Recovery plan from the incident's failed tools, gated by the tool policy + AI Aegis A3; `recovery_probe` declarations in `policies/tools.yaml`; `RecoveryCalls` in the runner protocol — `test_mcp_recovery_evidence.py` (unit, planner 13)
  - _Requirements: 1.1, 2_
- [x] 2. Runner replays every failed tool, one verdict per tool, limits + budget, unproven reported — unit (runner 5)
  - _Requirements: 1.2–1.4, 2.4_
- [x] 3. Agent reports `tool.succeeded`; tool-scoped R3 recovery with same-trace server span; vendored rule not fed tool successes (ADR-0017) — unit (agent 1), integration `test_mcp_recovery_evidence.py` 3 (real agent + MCP server through ingestion)
  - _Requirements: 3, 4.1_
- [x] 4. Incident API: `failed_service` / `failed_operation` per alert
  - _Requirements: 5.4_
- [x] 5. Driver: prepare waits and runs finish itself; deadline-bounded waits; live-patch guard (`NOT_RUN`); `NOT_COMPLETED`; strict MCP checks per tool
  - _Requirements: 5_
- [x] 6. Full suite, ruff, mypy — local 682 passed (GT-F001 recovery tests and vendored LayerTrace tests unchanged and passing)
  - _Requirements: 6_
- [x] 7. Remote CI PASS: GitHub Actions run 45174539316 on f3b6766. Deployed 2026-11-23 ~12:30Z with no live experiment and no queued/running jobs (api, worker rebuilt; runner synced and restarted). Lab target upgrade: operator commit `ad6b39e` in the lab repository ("lab target upgrade from GhostTrace f3b6766 (operator)": `agent/tools.py`, `agent/service.py` only, the lab copies were byte-identical to the pre-change sources; no fault or patch content), runner checkout `src-ad6b39ed0833-operator`, only `support-agent` rebuilt. Live check: one baseline agent chat (no fault) at 12:36:15Z → `tool.succeeded` (support-agent) + order-mcp `track_shipping` 200 server span in the same trace → 11 support-agent R3 alerts that had never closed (since 11-12) resolved on `tool:track_shipping` with the linked span; their incident `50ff3912…` resolved 12:37:19Z after the stable window. Run 1's incident `fa8d516a…` stays open: its `get_order` alert had no `get_order` success. Strict re-check (read-only, no files written): ai-8, 9, 10, 11 STRICT_PASS; mcp-1 STRICT_FAIL (2, 6, 7, 8).
- [x] 7a. Run 2 fault chat 1 (HTTP 500) — root cause from the real records, fixed before run 3
  - Evidence: inject job finished 13:55:12.548 with checks `deployed` + `config_applied` only; the driver posted
    fault chat 1 at 13:55:12.771; the agent's MCP streamable-HTTP connect to order-mcp failed (`httpx2.ConnectError:
    All connection attempts failed`, no order-mcp span in trace 66c1c711…); `MCPToolBackend` caught only
    `ToolCallFailed`, so the ExceptionGroup escaped LangGraph and `/chat` answered 500. Chat 2 (13:55:13.732)
    reached order-mcp at 13:55:15.598 and failed on the injected fault (order-api:8199 refused). A recreated
    order-mcp measured 1.48 s from container start to "Uvicorn running" (restore, 14:23:42.302 → 14:23:43.785).
  - Runner: inject and restore add a `ready` check — the recreated service accepts TCP on its own port, probed
    inside its container (readiness only, never business health; fails closed after 60 s or when it stops).
  - Agent: an unreachable MCP server is `ToolBackendUnavailable` (`error_class: mcp_unreachable`), a structured
    tool failure; `/chat` returns `failed_tools`. Non-transport exceptions still propagate.
  - Driver check 1b: every fault chat must fail with the incident's class on the reproduced tool
    (`mcp_unreachable` / HTTP 500 do not count); records without `failed_tools` keep the old check (legacy).
  - Tests: tests/unit/test_docker_lab_checks.py (+3), examples/.../tests/test_mcp_unreachable.py (8),
    tests/unit/test_lab_driver_fault_chats.py (9).
  - Full suite 702 passed; ruff and mypy clean; GitHub Actions run 45226373458 success on aeff326. Deployed
    2026-11-23 with no live experiment and no open job (api, worker rebuilt; runner synced and restarted). Lab
    target upgrade: operator commit `a1fc725` ("lab target upgrade from GhostTrace aeff326 (operator)",
    `agent/tools.py` and `agent/service.py` only; the lab copies were byte-identical to the pre-change sources),
    runner checkout `src-a1fc7253ab57-operator`, only `support-agent` rebuilt. Read-only pre-flight: 0 live
    experiments, 0 open jobs, runner online, lab.env at 8101, in-container port probes ok for order-api:8101,
    order-mcp:8102 and support-agent:8103, one baseline chat `succeeded` with `failed_tools: []`. Strict re-check
    in memory (no file written): ai-8..11 STRICT_PASS; mcp-1 and mcp-2 STRICT_FAIL as before (check 1b legacy).
- [x] 7b. Run 3 audit finding: correlated alerts closed with their primary. Fixed before run 4 (requirements 4.1a, 4.1b;
  ADR-0017 amendment 2026-11-24).
  - Root cause: `detect_incidents` attaches the other alertable events of a trace as children of the most specific
    one. `_resolve` closed every firing child with its primary, and both recovery queries looked only at primaries.
    In run 3, chat 1's `get_order` alerts were closed this way, in both incidents (R11 `e3c9be93`, agent R3
    `95dffeea`), before any `get_order` success.
  - Fix: no cascade. Span (R9) and linked tool recovery match every firing alert against its own source operation and
    service. The vendored rule never matched children (`resource_id` NULL), and that is unchanged.
  - Same class in GT-F001: a harness incident's R10 primary on `/orders/1001` had agent and MCP `get_order` children,
    and they closed on the route's success (test_approval_and_lab now requires their own success). The live GT-F001
    runs probe order-api directly and have no children; ai-8..11 re-check STRICT_PASS.
  - Incident API: each resolved alert has `recovery_evidence` (the stored recovery event, plus the linked span).
  - Driver:
    - Check 7 covers every alert of the run, at every level, including other incidents raised between the inject and
      the restore request. Each is checked against its stored recovery event: own operation and service, server
      2xx/3xx or linked tool success, closed at the event time, after the apply.
    - Checks 2 and 8 use every alert.
    - After the apply, one agent chat per failed tool. The questions are `ghosttrace.agent_prompt` in
      `policies/tools.yaml`. Check 6 requires each one, live, before the restore.
  - Tests: tests/unit/test_lab_driver_alert_recovery.py (28, including the negative track_shipping-does-not-close-
    get_order case and run 3's shape). The integration test in test_mcp_recovery_evidence.py uses one trace with two
    tools through the real agent and MCP server. test_approval_and_lab was updated.
  - Full suite 731 passed; ruff and mypy clean. GitHub Actions run 45307758169 success on 8ee4c8f. Deployed
    2026-11-24 with no live experiment and no open job (api and worker rebuilt, runner synced and restarted). No lab
    target change.
  - Read-only pre-flight:
    - 0 live experiments, 0 open jobs, runner online, no driver running.
    - lab.env at 8101, and port probes ok for all three services.
    - The baseline chat succeeded with `failed_tools: []`.
    - The `get_order` question produced an agent `tool.succeeded` and an order-mcp `get_order` 200 span in one trace.
    - 4 alerts are still firing from 2026-11-09 (R12 and 3 × R14, unrelated incidents), all before any run window.
  - Strict re-check in memory (no file written): ai-8..11 STRICT_PASS; mcp-1 and mcp-2 STRICT_FAIL; mcp-3 now
    STRICT_FAIL (checks 6 and 7). Run 3's record and its STRICT_PASS line stay unchanged.
- [x] 8. GT-F002 strict closed loop — only after the owner says 「现在开始」; approval and apply by the owner
  - Attempt 1 (2026-11-23, run 2): NOT_COMPLETED / STRICT_FAIL. Reached awaiting_approval 13:56:45Z (patch v1
    sha256:861cd226…f387 verified in the real sandbox); no approval or apply before the deadline 14:25:07Z; the driver
    stopped 89 s before the TTL, ran no post-apply check and restored the lab (verified, signed). Fault chat 1 also got
    an unhandled HTTP 500 (agent could not reach the just-recreated MCP server), which fails strict check 1b.
    Records: docs/evidence/lab-2026-11-23/mcp-2*. Task stays open.
  - Attempt 2 (2026-11-24, run 3): driver verdict STRICT_PASS. Every check ok, the owner applied at 01:22:09Z (deadline
    01:37:33Z), the incident resolved after the stable window, and the lab was restored (verified, signed). Chat 1 was a
    structured `connection_refused` failure, and the inject's ready check waited 1.67 s.
    Audit finding: chat 1's `get_order` alerts were children of `track_shipping` primaries and closed with them before
    any `get_order` success. That is against requirement 4.1, and check 7 does not cover child alerts.
    Records: docs/evidence/lab-2026-11-24/mcp-3*. Task stays open until the owner decides how to count it.
    Owner (2026-11-24): run 3's real business recovery is acknowledged, but it is not counted as a defect-free strict
    PASS. Fixed in task 7b.
  - Attempt 3 (2026-11-24, run 4, GhostTrace 8ee4c8f): STRICT_PASS, all checks ok under the extended check 7.
    - The owner approved at 02:01:49Z (deadline 02:27:00Z). The apply reached business_recovered with both failed
      tools replayed 3/3.
    - Agent chats on the live patch: the shipping question, plus `track_shipping` and `get_order`.
    - Incident 21431879 resolved after the stable window; the lab was restored (verified, signed).
    - Independent database audit: all 12 alerts of the run were closed by their own service and tool, after the apply.
      That includes the correlated `get_order` alerts and the agent's `get_order` child in incident 95dffeea. No
      cascade.
    - Side observation outside the criteria: 95dffeea is `state: resolved`, `workflow: investigating`. It was a
      reopened incident, and the sweep only finishes the workflow from detected or awaiting_approval.
    Records: docs/evidence/lab-2026-11-24/mcp-4*.
