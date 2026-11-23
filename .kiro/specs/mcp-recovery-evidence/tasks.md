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
- [ ] 7. Remote CI; deploy with no live experiment; strict re-check of runs ai-8..11 still STRICT_PASS and mcp-1 STRICT_FAIL (read-only)
- [ ] 8. GT-F002 run 2 — only after the owner says 「现在开始」; approval and apply by the owner
