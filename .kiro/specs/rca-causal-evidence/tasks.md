# Tasks — rca-causal-evidence

- [x] 1. Context: failure evidence ids and mapped failure frames (R1, R2, R4)
- [x] 2. Validator: precision/consistency, on-failing-path, point-of-failure depth, failure citation (R1–R4, R1a)
- [x] 3. Service: agreement by place, not file (R5)
- [x] 4. Unit + integration failure-path tests; existing tests unchanged (R6)
- [x] 5. Full suite, ruff, mypy, ledger, secret scan; push branch, remote CI — PASS: GitHub Actions run 44982487608 on 0a54abd (2026-11-22)
- [x] 6. Lab re-run of the RCA trials with the new validator — 2026-11-22, owner-authorised, `docs/evidence/lab-2026-11-22/rca-v4-*.json`: 5/5 PASS on a working setup (trials 3–7), `lab_fault.py:56` rejected as an outer frame in 3 of them, 0 wrong root causes accepted; trials 1–2 FAIL (deploy dropped the telemetry binding, recorded)
