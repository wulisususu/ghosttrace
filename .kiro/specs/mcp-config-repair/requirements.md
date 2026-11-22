# Requirements Document — Second real repair scenario: MCP configuration fault (P2)

> Written in a Claude Code session on 2026-11-22 **before** the implementation, for the owner's P2
> item: a second real repair scenario, preferably an MCP configuration fault, proving the repair
> pipeline is general rather than built around GT-F001. `tasks.md` is updated as tasks are done.

## Introduction

GT-F002 (the Order MCP server is configured with a wrong Order API port, so every tool call fails
with `connection refused`) already runs for real as a fault: inject, R11 diagnosis, verified restore
(RL-07, 3/3 on 2026-11-12). It cannot be *repaired*, because four parts of the pipeline only know
the GT-F001 shape (an HTTP 500 with a Python stack):

1. **Diagnosis location.** R11 names the refused address but no file, so a patch has nothing to
   point at.
2. **Reproduction input.** The manifest replays the first failed HTTP request of the trace; a tool
   call that cannot reach its dependency produces no failed HTTP request, so the manifest is refused.
3. **Sandbox.** The runner's sandbox starts PostgreSQL and the Order API only; there is no MCP server
   to call, and the Order API is not reachable under the name the configuration uses.
4. **Lab acceptance.** The business check after apply replays HTTP requests against the Order API
   only.

None of the fixes may name GT-F002, its port, its file or its tool in GhostTrace code. The
scenario's own catalogue entry (the trusted fixture, like `request.json_body` for POST replays) may
declare the replay input; `expected.yaml` stays out of every input, as before.

## Requirements

### Requirement 1 — A refused address points at the configuration that declares it

1. WHEN the top candidate is a configuration rule (R11) and names refused target addresses THEN the
   diagnosis SHALL locate, in the target's authorized non-code files at the lab repository HEAD, the
   lines that declare one of those addresses (`host:port`), and use the first match as the
   hypothesis location (file, line, `authorized: true`, `matched: "<host:port>"`).
2. A file outside the target's allowed paths, a denied glob (`.env*`, locks) or a Python file SHALL
   never be searched or named.
3. WHEN no authorized file declares the address THEN the location SHALL stay empty and the
   diagnosis SHALL record the missing evidence ("configuration declaring <address>").

### Requirement 2 — A failed tool call is a replayable input

1. WHEN an incident's trace has no failed HTTP request but has a failed tool call (`tool.failed`
   with a tool name) THEN the manifest SHALL replay that tool call through the MCP server.
2. The tool's arguments SHALL come only from the trusted fault catalogue entry of the running
   experiment (`request.tool_call` with the same tool name); the customer identity comes from the
   target's `repro_identity`. Telemetry never supplies arguments (it redacts them). Without a
   catalogue entry the manifest SHALL be refused with a clear reason.
3. The expected failure signature SHALL be the tool route (`mcp:<tool>`) and the observed error class
   (e.g. `connection_refused`).

### Requirement 3 — The sandbox runs the MCP server from the checked-out configuration

1. For an MCP replay the sandbox SHALL also start the MCP server from the same image, with the
   environment of the checked-out tree's `deploy/lab.env` (so the faulty or patched configuration is
   what runs), and the Order API reachable under the name that configuration uses (`order-api`).
2. The probe SHALL call the tool through the MCP protocol and report the route, whether it
   succeeded, and the error class; no tool output beyond that is printed.
3. Before/after verification SHALL run the scenario's tests with the checked-out configuration file
   available to them (`SUPPORT_LAB_ENV_FILE`).
4. All existing sandbox hardening (non-root, no capabilities, read-only root, internal network,
   limits) SHALL apply to the MCP container too.

### Requirement 4 — Lab acceptance replays the tool call against the live lab

1. After an apply to `order-mcp`, the business stage SHALL replay the tool call against the live lab
   MCP server and SHALL require every replay to succeed, plus the verification test (with the
   deployed configuration file) and the frozen regression suite.

### Requirement 5 — No weaker bar, no special case

1. `reproduced` / `verified` / `business_recovered` keep their meaning: the same number of runs, the
   same signature matching, the same attestation.
2. GT-F001 (HTTP replay) behaviour SHALL be unchanged; its tests stay green.
3. Unit and integration tests SHALL cover each requirement, including refusals (no catalogue entry,
   unauthorized file, address declared nowhere).
4. The full loop SHALL be run for real on the lab host; its result is recorded as it happens
   (PASS / FAIL / NOT_RUN), approval stays a human step.
