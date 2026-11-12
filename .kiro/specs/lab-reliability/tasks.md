# Implementation Plan — Lab reliability experiments

> Status is updated as the work is done in Kiro sessions (2026-11-09 onward).
> `[x]` = done with the named evidence; `[ ]` = open. Lab-host items are
> checked only when recorded in `docs/plan/remote-lab-pending.md`.

- [x] 1. Runner lab checks (	ests/unit/test_docker_lab_checks.py 13 tests, 	est_lab_experiment_saga.py +2; local LF clone: 103 passed across the 9 affected files)
  - [x] 1.1 Probe `--body` mode printing `lab_fault_active` from `/health`; unit test
    - _Requirements: 1.3, 1.4_
  - [x] 1.2 `checks` for code/config inject and restore (`deployed`, `config_applied`, `health`); fail closed
    - _Requirements: 1.1, 1.2, 1.5_
  - [x] 1.3 `checks` for fault-file inject and restore (`fault_active`, `fault_file_absent`, `fault_inactive`)
    - _Requirements: 1.3, 1.4_
  - [x] 1.4 Recorded-docker unit tests for every check, passing and failing
    - _Requirements: 4.1_
  - [x] 1.5 Integration: a failed restore check gives `restore_failed` with the checks recorded
    - _Requirements: 1.1, 4.1_
- [x] 2. Rollback drill patch (drills/health-drill.patch; 	est_rollback_drill_passes_every_patch_gate_unchanged)
  - [x] 2.1 `drills/health-drill.patch` (GT-F001 fix + `/health` 503 when OTLP is configured) with a README
    - _Requirements: 3.1_
  - [x] 2.2 Unit test: the drill passes the diff policy and the AI Aegis scanner for the default target; applies cleanly at the GT-F001 fault commit
    - _Requirements: 3.2_
- [x] 3. Lab drivers and evidence (scripts/lab/driver.py, summarise.py; no approve command)
  - [x] 3.1 `scripts/lab/` drivers for GT-F002, GT-F003 and the drill (stops before approval); evidence JSON; summariser
    - _Requirements: 2.3, 4.4_
- [ ] 4. CI
  - [ ] 4.1 ruff, mypy, ledger, tests green locally; push; CI PASS
    - _Requirements: 4.2_
- [ ] 5. Lab host
  - [ ] 5.1 Deploy; GT-F003 ×3
    - _Requirements: 2.1, 2.3_
  - [ ] 5.2 GT-F002 ×3
    - _Requirements: 2.2, 2.3_
  - [ ] 5.3 Drill prepared to `awaiting_approval`; owner approves and applies; rollback evidence recorded
    - _Requirements: 3.3, 3.4, 4.4_
- [ ] 6. Records
  - [ ] 6.1 `remote-lab-pending.md` (RL-07, RL-13), README, limitations, both specs' tasks, `kiro-usage.md`
    - _Requirements: 4.3_
