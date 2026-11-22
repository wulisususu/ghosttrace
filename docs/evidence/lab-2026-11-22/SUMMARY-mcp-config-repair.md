# Lab evidence 2026-11-22 — second real repair scenario: GT-F002 MCP configuration fault (P2)

Lab host: EC2 single VM, owner-authorised session. Control plane and runner at branch
`feat/mcp-config-repair` (`47a9055` for run 1, `ec53e80` for run 2), which builds on P0. The lab
repository got one operator commit first (`51d9412`, "lab target upgrade from GhostTrace 47a9055
(operator)": adds `src/support_target/client/mcp_probe.py`, no fault or patch content), because the
sandbox builds the target image from the lab repository. Model `deepseek-flash`; the support agent
answered the customer chats with the same model. Driver: `scripts/lab/driver.py mcp-prepare
--rehearsal` (stops at `awaiting_approval`, never approves, restores the experiment). Every file here
is `mode: real`. Nothing in GhostTrace names GT-F002, its port, file or tool; the scenario's catalogue
entry declares the tool-call input (`request.tool_call`), like `json_body` for POST replays.

| File | Result | What happened |
|---|---|---|
| `rehearsal-mcp-1.json` | **FAIL** | GT-F002 real (TTL 1800) → 3 agent chats failed (tool refused) → R11 `supported`, location **`deploy/lab.env:2`** (`config_declaration`, matched `order-api:8199`) → reproduction through the MCP sandbox **real, 3/3 `mcp:track_shipping` `connection_refused`** → LLM patch v1 `deploy/lab.env` 8199→8101 (basis `llm_001`) → real verification: before 1/0, after 1/0, regression 5/0, and all 3 patched tool calls **succeeded** — but the verdict scored them as "still error with a different failure" (an HTTP-only rule: no HTTP status = failure), so FAILED. Regenerations v2 and v3, fed that false failure, hit `max_tokens=4000` on every attempt (`finish_reason=length`, no JSON) and produced nothing. Experiment restored, verified, attested. |
| `rehearsal-mcp-2.json` | REHEARSAL_OK | After the verdict fix (`ec53e80`: a tool replay succeeds on exit 0, same `mcp:<tool>` route, no error class; a missing exit code still fails): same chain → reproduction real 3/3 refused → LLM patch v1 (8199→8101, basis `llm_001`, accepted on its second attempt) → real verification **PASSED, `verified=true`**, before 1/0, after 1/0, regression 5/0, attestation `verified` → `awaiting_approval` → not approved (rehearsal) → restored, verified, attested. |

What this shows: the same pipeline that repairs GT-F001 (a Python exception behind an HTTP 500)
repairs a different fault class — a wrong dependency address in a configuration file, observed only as
a failed MCP tool call — with a real reproduction, an LLM-written config patch and a real, attested
before/after verification. Two pipelines facts were found only by running it: the HTTP-only verdict rule
(fixed, unit test fails on the old code) and that patch regeneration after a contradictory failure
report can exhaust the token budget (recorded in `docs/limitations.md`). Not run: owner approval and
apply to `business_recovered` for GT-F002.
