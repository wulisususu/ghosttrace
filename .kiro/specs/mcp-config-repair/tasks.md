# Implementation Plan — MCP configuration repair

> `[x]` = done with the named evidence; `[ ]` = open.

- [x] 1. Configuration location for R11 (`diagnosis/config_location.py`) + unit and integration tests (`test_config_location.py` 6, `test_mcp_config_repair.py`)
  - _Requirements: 1_
- [x] 2. `McpToolCallSpec`, tool-call manifest, catalogue `request.tool_call` for GT-F002 + tests (`test_mcp_replay.py`, integration)
  - _Requirements: 2_
- [x] 3. MCP probe in the target client + tests (a real refusal through MCP in `test_mcp_replay.py`)
  - _Requirements: 3.2_
- [x] 4. Runner sandbox with the MCP server; tests get the checked-out `deploy/lab.env` + tests (`test_docker_executor_mcp.py` 8)
  - _Requirements: 3_
- [x] 5. Lab acceptance replays the tool call + tests; verdict for tool replays (exit 0 + route + no error class), found on the host (`test_verification_verdict.py` +4)
  - _Requirements: 4_
- [x] 6. Full suite, ruff, mypy, secret scan; branch pushed, remote CI — local 648 passed; remote CI PASS: GitHub Actions run 45051576498 on 9859f3e (2026-11-22)
- [x] 7. Lab run on the host: GT-F002 inject → R11 → reproduction → LLM patch → real verification → (owner approval → apply) — PASS: closed by task 8 (run 4, 2026-11-24, STRICT_PASS) and repeated on the integration deploy `e0605a4` (`mcp-smoke-1`, 2026-11-25, STRICT_PASS, `docs/evidence/lab-2026-11-25/SUMMARY.md`). Earlier: PARTIAL 2026-11-22 (`docs/evidence/lab-2026-11-22/SUMMARY-mcp-config-repair.md`): run 1 FAIL (verdict bug, fixed), run 2 verified real and attested, stopped at `awaiting_approval`
  - _Requirements: 5.4_
- [x] 8. Task B (owner, 2026-11-23): finish task 7 — GT-F002 real run with owner approval and Lab apply to `business_recovered`, agent task recovers. Before the run: `driver.py finish --kind mcp` asks the agent **before** the restore (it asked after, when the restored lab answers regardless of the patch) and writes a strict verdict for MCP runs (agent tool calls refused; R11 located in `deploy/lab.env`; LLM config patch touching only that file; runner MCP replays exit 0; agent chat succeeds before restore; alerts closed by `tool:track_shipping` after the apply; resolved after the stable window; restore verified)
  - Done 2026-11-24 by GT-F002 run 4: STRICT_PASS; records in docs/evidence/lab-2026-11-24/mcp-4* (the per-tool recovery and correlated-alert fixes are in spec mcp-recovery-evidence, tasks 7a and 7b).
  - _Requirements: 4, 5.4_
