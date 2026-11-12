# Requirements Document — Lab reliability experiments

> Written in a Kiro session on 2026-11-09 **before** the implementation, at the
> owner's request ("make GT-F002/F003 and the automatic rollback after a patch
> that breaks /health real, with tests, CI, lab evidence and failure evidence").
> Unlike `.kiro/specs/ghosttrace/`, which was reconstructed from history, this
> spec drives the work; `tasks.md` is updated as tasks are done.

## Introduction

The lab host (EC2, see `docs/plan/remote-lab-pending.md`) has run GT-F001 and
GT-F004 for real. Three gaps remain in RL-07 and RL-13:

- GT-F002 (MCP configured with a wrong Order API port) and GT-F003 (Order API
  answers HTTP 503 from a TTL-bounded fault file) have never run on the host.
- A restore reports `restore_verified=true` without checking anything: the
  runner sets it to `job.kind == "lab.restore_fault"`.
- The apply-to-lab failure path (stage `health_verified` fails, the runner
  redeploys the baseline, the saga ends `rolled_back`) has only run against a
  recorded `docker` stand-in.

Out of scope: a GT-F002 *repair* loop (reproduction and verification of an MCP
configuration fault need an order-mcp sandbox, which does not exist), GT-F006,
and anything that needs an extra VM.

## Requirements

### Requirement 1 — Restore and inject are verified, not asserted

**User Story:** As an operator, I want "restored" to mean the lab was checked
after the restore, so that a broken restore is never reported as success.

#### Acceptance Criteria

1. WHEN the runner restores a fault THEN it SHALL report `restore_verified=true` only after checks that the fault is gone; otherwise it SHALL report the failed check and the experiment SHALL become `restore_failed`.
2. WHEN a code or config fault is restored THEN the check SHALL confirm that the one labelled container of the service runs the image built from the restore commit and is running; for order-api it SHALL also confirm `GET /health` answers 200 inside the lab network.
3. WHEN a fault file (GT-F003) is restored THEN the check SHALL confirm the file is absent in the container and order-api's `/health` reports `lab_fault_active: false`.
4. WHEN a fault file is injected THEN the runner SHALL confirm order-api's `/health` reports `lab_fault_active: true` before reporting success; otherwise the injection SHALL fail (and be restored by the saga).
5. Each check SHALL be recorded in the result (`checks: [{name, ok, detail}]`) so the evidence shows what was verified.

### Requirement 2 — GT-F002 and GT-F003 on the real lab host

**User Story:** As a reviewer, I want each fault scenario to produce a real
failure, an incident with the right rule and a verified restore, repeatedly.

#### Acceptance Criteria

1. WHEN GT-F003 is injected THEN real traffic to order-api SHALL return 503, GhostTrace SHALL open an incident diagnosed by R12 (`dependency.unavailable`, never a code bug), and after the restore the same request SHALL return 200.
2. WHEN GT-F002 is injected THEN a real agent task that calls an order tool SHALL fail with a refused connection, GhostTrace SHALL open an incident diagnosed by R11 (`dependency.connection_refused`) pointing at the configuration, and after the restore the same task SHALL succeed.
3. Each scenario SHALL run at least 3 times on the lab host; every run's facts (experiment, jobs, attestation, incident, diagnosis, probes before and after) SHALL be saved as an evidence file, and failed runs SHALL be kept and reported, not dropped.
4. IF a run shows that the system does not meet criteria 1–2 THEN the gap SHALL be fixed in code with a test, or recorded as a known limitation; it SHALL NOT be described as passing.

### Requirement 3 — Automatic rollback after a verified patch that is unhealthy in the lab

**User Story:** As an approver, I want proof that a patch which passed the
sandbox but breaks the live service is rolled back automatically and the
service recovers.

#### Acceptance Criteria

1. The repository SHALL contain a documented drill patch that fixes GT-F001 (so it passes the real sandbox verification) and makes order-api's `/health` fail only where a variable set by the live lab and absent from the sandbox is present. It SHALL be labelled as a drill everywhere it is used.
2. The drill patch SHALL pass the same gates as any patch (diff policy, clean apply, AI Aegis skill scanner); submitting it SHALL use the normal manual-patch API and a human approval. No gate is bypassed for the drill.
3. WHEN the approved drill patch is applied THEN acceptance SHALL stop at `health_verified`, a `lab_acceptance` evidence artifact with the container log tail SHALL be uploaded, the runner SHALL redeploy the approved baseline and confirm it healthy, the saga SHALL end `rolled_back` with `service_recovered=true`, and the lab repository tree SHALL equal the baseline.
4. AFTER the rollback the service SHALL be healthy again (`GET /health` 200) and the patch SHALL be `failed`, never `applied_to_lab`.

### Requirement 4 — Evidence and verification

1. New behaviour SHALL have automated tests that run in CI (`pytest -m "not docker"`); runner checks SHALL be tested against the recorded `docker` stand-in, including their failure cases.
2. CI SHALL pass on the pushed commit before the lab runs.
3. Lab-host results SHALL be recorded in `docs/plan/remote-lab-pending.md` (source of truth) and summarised consistently in README, `docs/limitations.md` and the spec tasks.
4. Real fix approvals and applies SHALL be done by the owner; the agent prepares, drives everything else and stops before approval.
