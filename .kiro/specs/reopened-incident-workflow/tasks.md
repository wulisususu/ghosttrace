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
- [x] 5. Remote CI on the branch the owner pushed: run 45325523684 on `edde508`, success (backend,
  dependency-audit, web).
- [x] 6. Deployed `edde508` to the lab on 2026-11-25 (owner's go-ahead). Before: 56 experiments all `restored`, no
  pending jobs, lab tree clean. After: api healthy, worker up, runner active, 2 listeners on 8080, no worker errors.
  - The first sweep synced `95dffeea` at 2026-11-25 03:51:48Z: `investigating → resolved`, actor
    `ghosttrace:recovery`, basis `reopened: true`, `resolved_at` 2026-11-24T02:03:49Z, `investigating_since`
    2026-11-24T01:57:16Z.
  - New transition row and audit event seq 1954; earlier rows unchanged. Audit chain verify: ok, 1955 rows.
  - No incident is left in `resolved/investigating`.
