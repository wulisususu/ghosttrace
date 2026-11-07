# Quality steering

- Every result uses PASS / FAIL / NOT_RUN / BLOCKED (verification also
  INCONCLUSIVE / FLAKY). NOT_RUN is never counted as PASS.
- `verified` requires a real (non-simulated) before-fail / after-pass run plus
  independent regression; FakeRunner output is always `simulated`.
- Ported upstream tests must keep passing. New modules carry a
  `# Provenance:` header; `scripts/reuse_ledger.py --check` enforces it.
- Ruff + mypy + pytest (real PostgreSQL via pgserver) in CI.
