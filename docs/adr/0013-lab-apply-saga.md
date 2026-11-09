# ADR-0013: Apply-to-lab as a recoverable saga with an outbox job

- Status: accepted by the development agent; **awaiting confirmation by the rules owner** (rules §10, architecture change)
- Date: 2026-11-09
- Review finding: P1-03

## Context

`approval.service.apply_to_lab()` ran inside the HTTP request transaction:

1. mark the approval `consumed` (database, uncommitted);
2. `git apply` + `git commit` in the lab repository (external, immediate);
3. enqueue the `lab.apply_patch` runner job (database, uncommitted);
4. the request dependency (`db/session.py::get_session`) commits at the end.

If anything failed after step 2 (database commit error, process exit, job
creation error), the database rolled back but the git commit stayed: the lab
HEAD carried an applied patch while the database said the approval was still
active and no job existed. The failure hook (`apply_result`) had the same shape
in reverse: it ran `restore_tree` inside the runner-result transaction.

A git repository cannot join a PostgreSQL transaction, so the two can only be
made consistent by ordering, idempotent external steps and reconciliation.

## Decision

1. **Intent first, in one transaction.** The request validates (patch locked,
   `approved_for_lab`, active unexpired approval for the current digest and
   version, lab HEAD equal to the approved baseline), consumes the approval,
   inserts a `lab_applies` row in status `requested`, and enqueues a worker job
   `lab.apply.advance` (the outbox). It does **not** touch git. If this
   transaction fails, nothing happened anywhere.
2. **External steps run in the worker**, each under a row lock on the
   `lab_applies` row and each followed by its own commit:
   - `requested → committed`: commit the patch with trailers
     `GhostTrace-Lab-Apply: <apply id>` and `GhostTrace-Patch-Digest: <digest>`.
   - `committed → dispatched`: enqueue the runner job `lab.apply_patch` with the
     idempotency key `apply:<approval id>` (unchanged).
   - `rollback_pending → rolled_back`: restore the lab tree to the baseline with
     the trailer `GhostTrace-Lab-Rollback: <apply id>`.
3. **Every external step is idempotent by inspecting git first.** Before
   committing, the step looks at the lab HEAD:
   - HEAD is the baseline → apply (leftovers of an interrupted `git apply`
     touching only the patch's files are reset first; any other uncommitted
     change → `needs_attention`).
   - HEAD is a commit whose parent is the baseline, whose trailer names this
     apply and whose changed files equal the patch's files → adopt it, do not
     commit again.
   - HEAD moved elsewhere and no commit of this apply exists → `aborted`
     (`baseline_changed`); the approval is revoked and the patch returns to
     `proposed`, exactly like an expired approval.
   - Anything else (for example another commit on top of this apply's commit)
     → `needs_attention`; GhostTrace never rewrites lab history it does not
     recognise.
   Rollback adopts a HEAD that carries its rollback trailer, and treats a HEAD
   equal to the baseline as already rolled back.
4. **Runner results only touch the database.** Real success → `applied`
   (patch `applied_to_lab`); simulated success → `simulated`; failure →
   patch `failed`, apply `rollback_pending`, and a new outbox job in the same
   transaction.
5. **Reconciliation sweep** (worker, every sweep cycle): an apply in
   `requested`, `committed` or `rollback_pending` whose last step job is
   missing or terminal gets a new step job; after 5 attempts it becomes
   `needs_attention`. `GET /api/v1/lab-applies/{id}` reports the live lab HEAD
   and whether it matches the recorded state; `POST /api/v1/lab-applies/{id}/reconcile`
   (approver) re-drives an apply out of `needs_attention` after a human fixed
   the repository.
6. Every transition writes an audit event.

Statuses: `requested`, `committed`, `dispatched`, `applied`, `simulated`,
`rollback_pending`, `rolled_back`, `aborted`, `needs_attention`.

## Alternatives considered

- **Commit git after the database commit inside the request.** Removes the
  "git without database" case but creates "database without git" with no
  durable record of what is still to do. Rejected: still needs the saga.
- **Two-phase commit / prepared transactions.** Git has no prepare phase.
- **Let the runner do the git commit.** The runner must not write the
  authoritative lab repository (ADR-0006, ADR-0007: the control plane owns it,
  runners pull bundles).

## Consequences

- `POST /patches/{id}/apply-to-lab` now returns the outbox job id and the
  apply id; the lab commit appears when the worker runs (seconds later).
- New table `lab_applies` (migration `0002`).
- Fault Lab experiments (`lab/experiments.py`) still commit fault and restore
  trees to the lab repository inside the request transaction; they have the
  same class of problem and are **not** covered by this ADR (follow-up).
- Lab repository git calls run with `core.autocrlf=false` and byte-exact stdin,
  so the trailers, diffs and file lists are the same on every host.
