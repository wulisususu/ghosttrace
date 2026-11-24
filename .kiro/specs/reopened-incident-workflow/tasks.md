# Implementation Plan — Reopened incident workflow follows the recovery gate

> `[x]` = done with the named evidence; `[ ]` = open. Branch `fix/reopened-incident-workflow` (from
> `feat/mcp-recovery-evidence` at c06e04c).

- [x] 1. Guard: `workflow.check_resolution` (target `resolved` needs `state == resolved`); `investigating → resolved` allowed only through it
  - _Requirements: 2.1, 2.2_
- [x] 2. Sweep: `_resolve_investigation` after the gate and for already-resolved `investigating` incidents; time check against `resolved_at`
  - _Requirements: 1.1–1.4, 3.1_
- [x] 3. Regression tests `tests/integration/test_incident_reopen_workflow.py` (4 passed)
  - _Requirements: 3.2_
- [x] 4. Full suite 735 passed; ruff and mypy clean (local, 2026-11-24)
- [ ] 5. Remote CI on the pushed branch. Pushing needs the owner's go-ahead in this phase.
- [ ] 6. Deploy when no experiment is live. The next sweep then syncs `95dffeea` (run 4's agent incident:
  `resolved/investigating` → `resolved`; a new transition row, no rewrite). Read-only check afterwards.
