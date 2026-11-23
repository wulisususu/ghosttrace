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
- [ ] 8. GT-F002 run 2 — only after the owner says 「现在开始」; approval and apply by the owner
  - Attempt 1 (2026-11-23, run 2): NOT_COMPLETED / STRICT_FAIL. Reached awaiting_approval 13:56:45Z (patch v1
    sha256:861cd226…f387 verified in the real sandbox); no approval or apply before the deadline 14:25:07Z; the driver
    stopped 89 s before the TTL, ran no post-apply check and restored the lab (verified, signed). Fault chat 1 also got
    an unhandled HTTP 500 (agent could not reach the just-recreated MCP server), which fails strict check 1b.
    Records: docs/evidence/lab-2026-11-23/mcp-2*. Task stays open.
