# GT-F002 run 2 — 2026-11-23 — NOT_COMPLETED (STRICT_FAIL)

Started after the owner's 「现在开始」. Driver: `scripts/lab/driver.py mcp-prepare --run 2` (GhostTrace f3b6766,
lab target ad6b39e). Raw records: `mcp-2.json`, `mcp-2.log`, `mcp-2-strict.json`, `mcp-2-outcome.json`
(also in `/var/lib/ghosttrace-evidence/` on the lab host).

| Time (UTC) | Step | Result |
|---|---|---|
| 13:55:0x | baseline chat | succeeded (track_shipping via MCP) |
| 13:55:07 | inject GT-F002 | experiment 6295260b, real, attested, faulty commit 7c0a59c2 |
| 13:55:1x | 3 fault chats | chat 1: HTTP 500, no task (agent: unhandled `httpx.ConnectError` to the just-recreated MCP server); chats 2–3: `failed`, order-api connection refused |
| 13:55:15 | incident 55f78d69 | R11 `dependency.connection_refused`; alerts: 2 R11 primaries + 2 R3 children, all order-mcp `track_shipping` |
| 13:55:20 | diagnosis f9f525ad | `rules_and_llm`, partial; `deploy/lab.env:2` (authorized); LLM agrees with rules |
| 13:55:30 | reproduction 0967e163 | reproduced, real, 3/3 `mcp:track_shipping` connection_refused |
| 13:55:50 | patch 8c0b1381 v1 | LLM (deepseek-flash, patch-v2), `deploy/lab.env` 8199 → 8101, risk none |
| 13:56:00 | verification c92f63fa | PASSED, real: before 1/0, after 1/0, regression 5/0, attestation verified |
| 13:56:45 | awaiting_approval | digest `sha256:861cd226b6d575ca3ab125e4ae69e9ec3ff2e0b183bd3c556ee50bf0787ef387` |
| 14:23:38 | deadline step | no apply; 89 s left; driver stops waiting |
| 14:23:52 | restore | restored, verified, signed (restore commit 7bf0da23) |

No approval row exists for the patch; it stays `proposed`, the incident stays `awaiting_approval` / open (its alerts are
on the order-mcp instance the restore replaced). No post-apply check ran, so none is counted.

Strict checks: 1 fault real ok · 1b agent tool calls failed **FAIL** (chat 1 = 500, not `failed`) · 2 **FAIL** ·
3 LLM root cause and patch ok · 4 sandbox reproduction and verification ok · 5 owner apply before deadline **FAIL** ·
6 **FAIL** · 7 **FAIL** · 8 resolved **FAIL** · 8 lab restored verified signed ok.

Not exercised: per-tool replay, linked agent R3 recovery and the stable-window resolve after an apply (the
multi-tool path is covered only by `tests/integration/test_mcp_recovery_evidence.py`). Only `track_shipping` failed
in this run, so a successful run 2 would also not have replayed `get_order`.
