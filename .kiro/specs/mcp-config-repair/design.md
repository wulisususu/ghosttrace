# Design — MCP configuration repair

## 1. Configuration location (`diagnosis/config_location.py`, used by `diagnosis/engine.py::_enrich`)

`locate_declaration(target, addresses) -> dict | None`:
- candidate files: the target's `allowed_paths` entries that are files (not directories), not
  `.py`, and not matched by `repair_scope.deny_globs`; read at the lab repository HEAD
  (`LabRepo.show(head, path)`), else from `code_ref`;
- needles: `host:port` of every address (`http://order-api:8199` → `order-api:8199`);
- first line containing a needle → `{"file", "line", "authorized": True, "matched": needle,
  "source": "config_declaration"}`.
`_enrich` calls it when the top candidate is in `CONFIG_RULES`, has `target_addresses`, and no
stack-derived location exists; when it finds nothing it appends the missing evidence.

## 2. Tool-call replay (`runner/protocol.py`, `reproduction/manifest.py`)

`McpToolCallSpec(kind="mcp_tool", tool, arguments, identity_ref)`; `ReproductionManifest.input` is
`HttpRequestSpec | McpToolCallSpec` (distinct required fields, `extra=forbid`, so a stored HTTP
manifest still validates as HTTP). Arguments ≤ 4 KiB JSON, keys `[a-z_]{1,40}`.

`failing_tool_call(session, incident)`: first `tool.failed` event of the trace with a tool name
→ `{tool, error_class}`. `replay_tool_arguments(scenario_id, tool)`: from the catalogue entry's
`request.tool_call` (`name` must match); `customer_key` is filled from `repro_identity`.
Expected signature: `route="mcp:<tool>"`, `exception_type=<error_class>`.

## 3. Sandbox (`runner/executors/docker.py`)

`_start_stack(..., mcp=True)`:
- the Order API container also gets the network alias `order-api`;
- an MCP container `gt-mcp-<suffix>` from the same image, command
  `python -c "from support_target.order_mcp.server import main; main()"`, env = the checked-out
  `deploy/lab.env` (`KEY=VALUE` lines, `SUPPORT_` keys only) + service token +
  `SUPPORT_MCP_URL=http://gt-mcp-<suffix>:8102/mcp`; same hardening;
- `stack["mcp_url"]`.

Probe: `support_target.client.mcp_probe TOOL IDENTITY --args-b64 B64` (MCP `Client` over streamable
HTTP to `SUPPORT_TEST_MCP_URL`); prints `{"route": "mcp:<tool>", "ok": bool, "error_class": …}`.
`error_class` is `connection_refused` when the tool error says the dependency refused the
connection, `tool_error` otherwise; `RunOutcome.exception_type = error_class` (None on success).

Tests: `SUPPORT_LAB_ENV_FILE=/checks/deploy/lab.env`, with the checkout's `deploy/` mounted read-only.

## 4. Lab acceptance

`_lab_business`: for an MCP manifest, replay against `http://order-mcp:8102/mcp` on the lab network;
a run is bad when it reports an error class or the route differs; the verification test gets the
deployed checkout's `deploy/lab.env`.

## Tests

- `tests/unit/test_config_location.py`: match, deny glob, `.py` skipped, directory skipped, nothing found.
- `tests/unit/test_mcp_replay.py`: spec validation, manifest from a `tool.failed` trace with a
  catalogue entry, refusal without one, signature matching, probe argument parsing and output.
- `tests/unit/test_docker_executor_*`: MCP stack arguments (alias, env from lab.env, hardening).
- integration: R11 incident → diagnosis with the config location → manifest with the tool call.
