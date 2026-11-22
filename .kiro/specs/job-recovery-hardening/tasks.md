# Implementation Plan — Job recovery hardening

> `[x]` = done with the named evidence; `[ ]` = open.

- [x] 1. Failing tests for the worker paths (cancel, lease lost, completion after the lease moved, timeout, permanent error, stale cancel) — `tests/integration/test_job_recovery.py`; on the unfixed code the cancel, lease-lost, completion-after-move and stale-cancel tests fail (`TimeoutError`/`CancelledError`, `LeaseLost` escaping `run_once`, "cancelled before start")
  - _Requirements: 1, 2, 3_
- [x] 2. Failing tests for runner jobs that end dead or cancelled without a report (apply, inject, repro, verify; single delivery; late report) — all failed on the unfixed code (`KeyError: runner_jobs_dead_lettered`: the sweep was never run)
  - _Requirements: 4_
- [x] 3. Worker: one transaction for handler and completion; heartbeat cancels the handler on cancel or lost lease; `LeaseLost` never escapes; `queue._owned` and `queue.cancel` reload the row
  - _Requirements: 1, 2, 3_
- [x] 4. Runner: `dispatch.deliver()` records hook delivery; dead/cancelled sweep wired into `run_all` as `runner_jobs_dead_lettered`
  - _Requirements: 4_
- [x] 5. Full suite, ruff, mypy, secret scan; branch pushed, remote CI — local PASS 2026-11-22: 588 passed, ruff and mypy clean (151 files), secret scan 0 findings, `test_job_recovery.py` 13 passed ×3 runs; remote CI PASS: GitHub Actions run 45033443751 on f0a1388
- [x] 6. Reused idempotency key → 409 (`queue.IdempotencyConflict` + one API handler); `test_a_reused_key_for_another_job_is_409_not_500` fails on the old code (`ValueError` escapes), passes now
  - _Requirements: 5_
