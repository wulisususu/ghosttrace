# GT-F002 run 3 — 2026-11-24 — driver STRICT_PASS, with an open audit finding

Started after the owner's 「现在开始」. Driver: `scripts/lab/driver.py mcp-prepare --run 3` (GhostTrace aeff326,
lab target a1fc725). Raw records: `mcp-3.json` (the strict verdict is embedded under `strict`) and `mcp-3.log`. Both
are also in `/var/lib/ghosttrace-evidence/` on the lab host. The driver's files are copied unchanged.

| Time (UTC) | Step | Result |
|---|---|---|
| 01:07:3x | baseline chat | succeeded, `failed_tools: []` |
| 01:07:43 | inject GT-F002 | experiment 72deb466, real, attested, faulty commit 8d19f9c2; checks deployed, config_applied, **ready** (order-mcp :8102 accepted after 2 polls, 1670 ms) |
| 01:07:4x | 3 fault chats | all `failed`, all with the injected class: chat 1 `track_shipping` + `get_order` connection_refused; chats 2–3 `track_shipping` connection_refused. No HTTP 500, no `mcp_unreachable` |
| 01:07:44 | incident e3c9be93 | R11 `dependency.connection_refused` |
| 01:0x | diagnosis 5739f236 | `rules_and_llm`, supported; `deploy/lab.env:2`, matched `order-api:8199`, authorized |
| 01:0x | reproduction | reproduced, real |
| 01:0x | patch ef239289 v1 | LLM (deepseek-flash, patch-v2), `deploy/lab.env` 8199 → 8101, risk none, no violations |
| 01:0x | verification 508a98d9 | PASSED, real: before 1/0, after 1/0, regression 5/0, attestation verified |
| 01:09:44 | awaiting_approval | digest `sha256:861cd226b6d575ca3ab125e4ae69e9ec3ff2e0b183bd3c556ee50bf0787ef387`; deadline 01:37:33 |
| 01:22:09 | owner approval | `approver` (the owner, in the console); consumed 01:22:21 |
| 01:22:21 | lab apply e00472ff | requested → committed → dispatched → deployed → health_verified → business_recovered |
| 01:22:41–50 | runner replays | `mcp:track_shipping` ×3 and `mcp:get_order` ×3, all exit 0 |
| 01:22:57 | agent chat (live patch) | succeeded, `failed_tools: []` |
| 01:23:46 | incident | resolved (65.7 s after the last alert ended; stable window 60 s) |
| 01:24:09 | restore | restored, verified, signed; checks deployed, config_applied, ready, health |

Driver strict checks: all ok. 1 fault real · 1b agent tool calls failed (new stricter form: every chat `failed` with
`connection_refused` on the reproduced tool) · 2 alerts fired and incident open until apply · 3 LLM root cause and
patch · 4 sandbox reproduction and verification · 5 owner approved and applied before the deadline · 6 MCP tools and
agent task succeed after the fix (both failed tools, 3 replays each, nothing unproven) · 7 alerts closed by a business
route · 8 resolved after recovery and the stable window · 8 lab restored, verified, signed.

The chat 1 HTTP 500 fix is confirmed live. The inject's `ready` check waited 1.67 s for order-mcp, which is the gap
that caused run 2's 500. All three fault chats returned structured failures carrying the injected class.

## Audit finding (not covered by the strict checks)

Chat 1 failed on `get_order` too. That raised three alerts for `get_order`, and each was attached as a **child** of a
`track_shipping` primary alert:

| Alert | Failed operation | Ended | `recovery_operation` |
|---|---|---|---|
| R11 child | order-mcp / get_order | 01:22:41.016 | tool:track_shipping |
| R3 child | order-mcp / get_order | 01:22:41.016 | tool:track_shipping |
| R3 child | support-agent / get_order | 01:22:58.505 | tool:track_shipping |

The first `get_order` success (an order-mcp span, HTTP 200) is at 01:22:46.8. All three `get_order` alerts closed
before it: they closed with their `track_shipping` parents. No `get_order` success was ever reported by the support
agent.

This is against requirement 4.1 of `mcp-recovery-evidence`: one tool never closes another. Strict check 7 and
`tests/integration/test_mcp_recovery_evidence.py` look only at primary alerts, so neither catches it.

The incident itself resolved at 01:23:46, after the real `get_order` replays succeeded. The apply's
`business_recovered` stage does require those replays to succeed. So the end state is backed by real evidence, but
the alert gate did not enforce it for `get_order`.

Status: the driver verdict is recorded as written (STRICT_PASS). Spec task 8 stays open until the owner decides how to
count this run given the finding.
