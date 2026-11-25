# GT-F002 run 4 — 2026-11-24 — STRICT_PASS (audit: no defect found)

Started after the owner's 「现在开始」. Driver: `scripts/lab/driver.py mcp-prepare --run 4` (GhostTrace 8ee4c8f:
no cascade for correlated alerts, strict check 7 over every alert of the run, per-tool agent chats; lab target
a1fc725). Raw records: `mcp-4.json` (strict verdict embedded under `strict`) and `mcp-4.log`. Both are also in
`/var/lib/ghosttrace-evidence/` on the lab host. The driver's files are copied unchanged.

| Time (UTC) | Step | Result |
|---|---|---|
| 01:57:0x | baseline chat | succeeded, `failed_tools: []` |
| 01:57:0x | inject GT-F002 | experiment 67862051, real, attested, faulty commit 28263d47; checks deployed, config_applied, ready (order-mcp :8102 after 3 polls, 2862 ms) |
| 01:57:1x | 3 fault chats | all `failed` with the injected class: chat 1 `track_shipping`; chat 2 `track_shipping` + `get_order`; chat 3 `track_shipping`, all `connection_refused` |
| 01:57:11 | incident 21431879 | R11 `dependency.connection_refused` |
| 01:5x | diagnosis 62f10ba5 | `rules_and_llm`, supported; `deploy/lab.env:2`, matched `order-api:8199`, authorized |
| 01:5x | patch 6bb3be48 v1 | LLM (deepseek-flash, patch-v2), `deploy/lab.env` 8199 → 8101, risk none |
| 01:5x | verification 8785290d | PASSED, real: before 1/0, after 1/0, regression 5/0, attestation verified |
| 01:58:4x | awaiting_approval | digest `sha256:861cd226b6d575ca3ab125e4ae69e9ec3ff2e0b183bd3c556ee50bf0787ef387`; deadline 02:27:00 |
| 02:01:49 | owner approval | `approver` (the owner, in the console); consumed 02:02:01 |
| 02:02:01 | lab apply 9fdcaddf | requested → … → business_recovered (02:02:30); runner replays `mcp:track_shipping` ×3 and `mcp:get_order` ×3, all ok |
| 02:02:34 | after_apply | `/health` 200, `/orders/1001` 200 on the live patched lab |
| 02:02:36 | after_chat | shipping question: succeeded, `failed_tools: []` |
| 02:02:39 | agent_tool_chats | `track_shipping` succeeded, `get_order` succeeded, nothing unproven |
| 02:03:39 | incident 21431879 | resolved / resolved (61.8 s after the last alert ended; stable window 60 s) |
| 02:03:5x | restore | restored, verified, signed; checks deployed, config_applied, ready, health |

Strict checks, all ok:
- **1:** fault real.
- **1b:** every fault chat failed with `connection_refused` on the reproduced tool.
- **2:** all 12 alerts end after the apply.
- **3:** LLM root cause and patch.
- **4:** sandbox reproduction and verification.
- **5:** owner approved and applied before the deadline.
- **6:** both failed tools replayed 3/3; agent chats on the live patch: shipping, plus one per failed tool.
- **7:** every alert, primary and correlated, in this incident and in the agent's `tool.failure` incident 95dffeea, closed by its own stored recovery event after the apply.
- **8:** resolved after the stable window.
- **8:** lab restored, verified and signed.

## Independent audit (from the database, not the driver's output)

Twelve alerts started in the run window. Every one of them is resolved by an event of its own service and its
own tool. That event's time equals the alert's close time and is after the apply (02:01:49). None carries a cascade
marker.

- **order-mcp, `track_shipping`** (2 R11 primaries, 3 R3 children): MCP server span `track_shipping` 200 at 02:02:21.5.
- **order-mcp, `get_order`** (R11 child, R3 child; correlated under a `track_shipping` primary, as in run 3): MCP
  server span `get_order` 200 at 02:02:26.7, the runner's replay. They are not closed by `track_shipping`.
- **support-agent, `track_shipping`** (one R3 child in 21431879; two R3 primaries in 95dffeea): agent
  `tool.succeeded` at 02:02:37.7, with a linked order-mcp `track_shipping` span in the same trace.
- **support-agent, `get_order`** (R3 child in 95dffeea): agent `tool.succeeded` at 02:02:42.3, with a linked
  order-mcp `get_order` span in the same trace. This is from the per-tool agent chat. Before the fix this alert
  would have closed with its `track_shipping` primary.

Run 3's finding is not repeated.

## Side observation (outside the strict criteria)

The agent's incident 95dffeea (`tool.failure`, same fingerprint as in run 3) is `state: resolved` but
`workflow_status: investigating`. Detection reopened it (resolved → investigating, "same fingerprint fired again
after resolution"). The recovery sweep moves the workflow to `resolved` only from `detected` or
`awaiting_approval`, so the workflow stays `investigating` after the gate passed. Its alerts are all proven by
their own evidence. This is a workflow display gap that existed before today's change, and it is not part of the
strict closed-loop acceptance.
