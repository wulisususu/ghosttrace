# Requirements Document — Job recovery hardening (P1)

> Written in a Claude Code session on 2026-11-22 **before** the implementation,
> for the owner's P1 item "Runner/Saga/TTL/回滚/任务恢复异常测试". `tasks.md`
> is updated as tasks are done.

## Introduction

The lease queue (O7), the apply-to-lab saga (ADR-0013) and the Fault Lab saga
(ADR-0016) already have crash tests for their own steps. Reading the code paths
that *connect* them found four gaps that no test exercised:

1. **The in-process worker ignores cancellation.** `worker.main.run_once`
   heartbeats a running job but throws away the `cancel_requested` answer. A
   cancelled diagnosis or patch job keeps running (and keeps calling the model)
   and is then recorded as `succeeded`.
2. **The worker ignores a lost lease.** When the lease expired and another
   worker reclaimed the job, the first worker keeps running, commits its side
   effects in its own transaction, and only then fails in `queue.complete`.
   Its error path calls `queue.fail`, which raises `LeaseLost` again, so the
   exception escapes `run_once` (it ends `drain()`), and the work was done twice
   (for example two patch candidates for one job).
3. **Dead runner jobs are never handed to their result hook.**
   `runner.dispatch.sweep_dead_runner_jobs` exists but nothing calls it. A runner
   job is dead-lettered when its lease expires during another runner's claim,
   but its hook never runs, so a reproduction stays `running`, a verification
   stays `running`, an apply stays `dispatched` (its git rollback is never
   scheduled), and an inject stays `preparing`. If no runner claims again, the
   expired job is not even moved out of `running`.
4. **Cancelled runner jobs without a runner report are never handed to their
   hook either.** An operator cancelling a queued runner job, or a cancel
   request that is never acknowledged because the runner died, ends the job
   `cancelled` with nothing telling the domain record.

None of the fixes may loosen a gate: a cancelled, timed-out, lost or dead job
must never count as a success, and a result hook must never move a saga
backwards.

## Requirements

### Requirement 1 — The worker stops a job it was told to stop

**User Story:** As an operator, I want cancelling a running worker job to stop
it, so a long model call does not run on and get recorded as a success.

1. WHEN a heartbeat reports `cancel_requested` THEN the worker SHALL cancel the
   running handler and record the job `cancelled`.
2. A cancelled handler's database work SHALL be rolled back (nothing it wrote
   is committed).
3. IF the handler already committed and completed before the cancellation took
   effect THEN the job SHALL keep its true terminal status.
4. A cancel issued from a stale view of a job that a worker has since claimed
   SHALL become a cancel request, never "cancelled before start" (found while
   writing the tests: `queue.cancel` trusted the caller's cached row; it now
   locks and reloads it).

### Requirement 2 — The worker never finishes a job it no longer owns

**User Story:** As an operator, I want a job reclaimed by another worker to be
done once, so a slow worker cannot create a second patch or diagnosis.

1. The handler's database work and the job completion SHALL commit in one
   transaction; IF the lease is no longer held at completion THEN neither SHALL
   be committed.
2. WHEN a heartbeat finds the lease lost THEN the worker SHALL cancel the
   running handler.
3. A lost lease SHALL NOT raise out of `run_once`; it SHALL be reported as
   `lease_lost` and SHALL NOT change the job, which the new owner holds.
4. Model usage records (daily token and request caps) SHALL survive the
   rollback (they are written in their own transaction).

### Requirement 3 — Timeouts and failures commit nothing partial

1. WHEN a handler exceeds `timeout_seconds` THEN its work SHALL be rolled back
   and the job SHALL be retried until `max_attempts`, then `failed`.
2. WHEN a handler raises a permanent error THEN its partial work SHALL be
   rolled back and the job SHALL be `failed` without retry.

### Requirement 4 — Every terminal runner job reaches its domain record

**User Story:** As an operator, I want a runner crash or a cancel to end the
reproduction, verification, apply or experiment that was waiting for it, so
nothing stays "running" forever and a failed apply is rolled back.

1. The periodic sweeps SHALL expire runner leases and hand every runner job
   that ended `dead` or `cancelled` without a runner report to its result hook
   with `result=None` and the job error.
2. Each hook SHALL be delivered at most once per job; the delivery SHALL be
   recorded on the job so a later sweep does not repeat it.
3. Hooks delivered by the runner endpoints (result, failure, cancelled) SHALL
   be recorded the same way so the sweep does not deliver them again.
4. A dead `lab.apply_patch` job SHALL schedule the git rollback (`rollback_pending`
   → `rolled_back`); a dead `lab.inject_fault` job SHALL fail the experiment and
   schedule its restore; a dead `repro.run` SHALL block the reproduction; a dead
   `verify.run` SHALL record `BLOCKED`, never verified.
5. A late runner report for a job that already went dead SHALL be refused
   (`lease_lost`) and SHALL NOT change the domain record.

### Requirement 5 — A reused idempotency key is the client's conflict (added 2026-11-22)

Found on the lab host: the request-level replay record (`idempotency_records`, with a TTL) had
expired, while the job keeps its idempotency key for good; the same key for a different payload
reached `queue.enqueue`, whose `ValueError` became an HTTP 500.

1. A key that already names a different job SHALL be answered `409 idempotency_key_reused` by every
   endpoint that enqueues a job, and nothing new SHALL be queued.
