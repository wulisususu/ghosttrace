# Implementation Plan — MCP configuration repair

> `[x]` = done with the named evidence; `[ ]` = open.

- [ ] 1. Configuration location for R11 (`diagnosis/config_location.py`) + unit and integration tests
  - _Requirements: 1_
- [ ] 2. `McpToolCallSpec`, tool-call manifest, catalogue `request.tool_call` for GT-F002 + tests
  - _Requirements: 2_
- [ ] 3. MCP probe in the target client + tests
  - _Requirements: 3.2_
- [ ] 4. Runner sandbox with the MCP server; tests get the checked-out `deploy/lab.env` + tests
  - _Requirements: 3_
- [ ] 5. Lab acceptance replays the tool call + tests
  - _Requirements: 4_
- [ ] 6. Full suite, ruff, mypy, secret scan; branch pushed, remote CI
- [ ] 7. Lab run on the host: GT-F002 inject → R11 → reproduction → LLM patch → real verification → (owner approval → apply)
  - _Requirements: 5.4_
