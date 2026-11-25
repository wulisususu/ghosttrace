# Design — Job recovery hardening

## Worker (`src/ghosttrace/worker/main.py`)

`run_once` claims a job, then runs one task, `work`, which opens a single
`session_scope`, runs the handler and calls `queue.complete` in that same
session, so the handler's writes and the completion commit together.
`queue._owned` reloads the job row (`populate_existing`, `FOR UPDATE` on
PostgreSQL), so a lease taken by another worker is seen even if the handler
session had the row cached.

A `keep_alive` task heartbeats in its own session every `lease/3` seconds:

| heartbeat outcome | action |
|---|---|
| `cancel_requested` | `interrupt = "cancelled"`; `work.cancel()` |
| `LeaseLost` | `interrupt = "lease_lost"`; `work.cancel()` |
| other error (database blip) | ignored; retry on the next beat |

`run_once` waits with `asyncio.wait_for(work, timeout_seconds)`; the
cancellation unwinds `session_scope`, which rolls back. Then:

| how `work` ended | job transition (own session) | summary status |
|---|---|---|
| returned | already completed in `work` | `succeeded` |
| cancelled, `interrupt == "cancelled"` | `acknowledge_cancel` | `cancelled` |
| cancelled, `interrupt == "lease_lost"` | none | `lease_lost` |
| `LeaseLost` from `complete` | none | `lease_lost` |
| `PermanentJobError` | `fail(retryable=False)` | `failed` |
| `TimeoutError` / other | `fail(retryable=True)` | `queued` or `failed` |

Every transition after the handler goes through `_transition`, which turns
`LeaseLost` into the `lease_lost` summary instead of raising. When
`run_once` itself is cancelled (process shutdown), the cancellation propagates
and the lease simply expires.

Saga step handlers (`lab.apply.advance`, `lab.experiment.advance`) commit after
each step on purpose (each step is re-entrant and adopts its own git commit);
only their final completion joins the step session, which changes nothing for
them.

## Runner hook delivery (`src/ghosttrace/runner/dispatch.py`)

`deliver(session, job, result, error)` runs the kind's hook and stamps
`job.result = {"result_hook": "delivered", ...}` when the job has no result
of its own (failed, dead and cancelled jobs never have one). It is used by
`record_result`, `record_failure`, the `/cancelled` endpoint and the sweep.

`sweep_dead_runner_jobs` expires runner leases, then delivers the hook for
every runner job with `status in (dead, cancelled)` and `result IS NULL`
(oldest first, bounded batch, `SKIP LOCKED` on PostgreSQL). It is added to
`worker.sweeps.run_all` as `runner_jobs_dead_lettered`.

The hooks already ignore deliveries that do not match the saga's current state
(apply not `dispatched`, inject job not current, restore not `restoring`), so
no saga moves backwards. A late runner report after the job went dead fails in
`queue._owned` (the lease token was cleared) and the endpoints answer `409
lease_lost`.

## Tests

`tests/integration/test_job_recovery.py` (real PostgreSQL):

- worker: cancel during the handler; lease lost during the handler (heartbeat);
  lease moved before completion; timeout retried then failed; permanent error;
  success commits work and completion together; model usage survives a rollback.
- runner: dead `lab.apply_patch` → rollback → `rolled_back`; dead
  `lab.inject_fault` → `failed` and restore scheduled; dead `repro.run` →
  blocked; dead `verify.run` → `BLOCKED`, not verified; queued runner job
  cancelled → hook delivered once; endpoint-delivered failures are not
  delivered again; late report after dead-lettering → 409.

Each worker test was run against the unfixed `run_once` first and fails there.
