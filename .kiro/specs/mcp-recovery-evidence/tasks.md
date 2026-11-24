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
- [ ] 8. GT-F002 run 2 — only after the owner says 「现在开始」; approval and apply by the owner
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
