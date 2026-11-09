# ADR-0016: Fault Lab inject and restore as a recoverable saga

- Status: accepted (2026-11-09)
- Follows: ADR-0013 (apply-to-lab saga), whose Consequences named this as the follow-up.

## Context

Before this change, `lab/experiments.py` committed to the lab repository from inside the request
transaction:

- **Inject:** `commit_patch` ran before the experiment row existed.
- **Restore:** `restore_tree` ran before the status change and the runner job.
- **Inject-failure hook:** the hook ran `restore_tree` inside the runner-result transaction.

A database failure after the git commit left the lab HEAD ahead of the database. Three things followed:

- A fault commit could exist with no experiment row.
- A retried request then failed with `fault_patch_failed`.
- The TTL sweep committed many rows in one transaction, so one failing row rolled back the database state of restores that were already in git.

There were also these problems:

- **Commits could not be traced.** Commits had no experiment id, so a crashed step could not be recognised.
- **Starts raced.** The "one live experiment per target" check was an unlocked SELECT.
- **Restores raced.** A manual restore and the TTL sweep could both submit restore jobs, because the idempotency keys were random.
- **Late inject results.** A late inject result could move a restoring experiment back to `running`.
- **Restores could overwrite other commits.** A restore reset the tree to the baseline even when other commits had been made on top of the fault.

## Decision

Inject and restore use the same saga and outbox pattern as apply-to-lab.

1. **Requests touch the database only.**
   - `POST /lab/experiments` validates the request and takes a row lock on the target, which serialises the live check.
   - It refuses a start while another live experiment or an in-flight apply-to-lab exists on the target.
   - It reads `HEAD` and checks `git apply --check` (read-only, so the API still fails fast with `fault_patch_failed`).
   - It records `requested` and queues a `lab.experiment.advance` worker job in the same transaction.
   - Restore (manual, TTL watchdog, or inject failure) locks the row, records `restore_requested` and queues a step. It is idempotent while a restore is already under way.
   - The `job_id` in the 202 response is now the first step job. The step creates the runner inject job and records it as `inject_job_id`.
2. **The worker runs one step per transaction** and commits after each step:

   ```
   requested ──fault commit──▶ fault_committed ──dispatch──▶ preparing ──runner──▶ running
   (live) ──restore──▶ restore_requested ──restore commit──▶ restore_committed ──dispatch──▶ restoring
          ──runner──▶ restored | restore_failed
   ```

   Fault kinds that do not use git (fault file, prompt injection) pass the commit steps without touching git.
3. **Git steps are idempotent.**
   - Commits carry the trailers `GhostTrace-Lab-Experiment: <id>` and `GhostTrace-Lab-Step: fault|restore`.
   - **Fault step:**
     - HEAD equals the recorded baseline: the step commits the fault. If it finds leftovers of its own interrupted `git apply`, it resets them first.
     - HEAD is this experiment's fault commit on the baseline: the step adopts the commit.
     - The fault commit is deeper in history: `needs_attention`.
     - HEAD is anything else: `failed` with `baseline_changed`, and nothing is written to git.
   - **Restore step:**
     - HEAD is the fault commit: the step commits the baseline tree.
     - HEAD is this experiment's restore commit: the step adopts it.
     - The tree already equals the baseline (for example, an applied fix): nothing is committed.
     - The fault was never committed: nothing is done in git.
     - Anything else: `needs_attention`. **A restore never overwrites commits the experiment did not make.**
   - Runner jobs get deterministic idempotency keys: `inject:<id>` and `restore:<id>:<step>`.
4. **Runner result hooks write the database only.** An inject failure requests a restore through the saga. A result whose job does not match the experiment's current job is ignored. So is a result that arrives after the saga has moved on, for example a late inject result after a restore was requested.
5. **Reconcile.** The worker sweep re-queues steps whose job is missing or finished. After 5 attempts it gives up with `needs_attention`. `POST …/restore` re-drives `needs_attention` and `restore_failed`.
6. **Schema.** Migration `0004` widens `status` to 24 characters and adds the new states to the CHECK. It adds the columns `step_job_id`, `step_attempts`, `steps_scheduled`, `attention_from`, `restore_commit`, `restore_reason`, `restore_requested_by` and `history`. Existing rows keep their status.

## Consequences

- **Database failure in a request.** A request transaction that fails leaves nothing in git (tested). A crash after a git step and before its database commit is adopted on the next step instead of being repeated (tested for both the fault and the restore).
- **Git happens later.** Callers that expected git to change synchronously must wait for the worker step. The UI shows the new states, and a restore cannot be requested again while one is under way.
- **A restore can now stop in `needs_attention`.** If the lab repository moved past the fault with a different tree, a person must resolve the repository first and then restore again. Before this change the restore silently reset the tree.
- **After an inject failure, every fault kind now gets a restore job.** Before, only git faults did. This also cleans up a partly written fault file.
- **Remaining gap.** Git operations of the two sagas are not serialised by a per-repository lock. Both sagas only commit when HEAD is exactly what they expect, and otherwise stop without writing. Starting an experiment is also refused while an apply is in flight.
