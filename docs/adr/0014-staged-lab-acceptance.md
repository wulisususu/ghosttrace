# ADR-0014: Apply-to-lab acceptance in three stages with automatic recovery

- Status: accepted by the development agent; **awaiting confirmation by the rules owner** (rules §10, architecture change)
- Date: 2026-11-09
- Review finding: P1-04

## Context

After `docker compose up -d --build`, the Docker executor only checked that exactly
one labelled container was running (`runner/executors/docker.py::_lab_rebuild`),
and the saga (ADR-0013) then marked the patch `applied_to_lab`. A running
container can be `unhealthy`, crash-loop a few seconds later, or answer the
business request with the same 500 as before: "deployed" was reported as
"fixed".

## Decision

1. **Three acceptance stages, each with its own evidence**, run by the runner in
   the same `lab.apply_patch` job and reported as `RunnerResult.acceptance`
   (`LabAcceptanceReport`):
   - `deployed` — the service was rebuilt from `applied_commit` and its single
     labelled container runs the image just built (container image ID equals
     the built image ID), not an older one;
   - `health_verified` — within `health_timeout_seconds` (default 120) Docker
     reports `healthy`; for services without a healthcheck the container must
     stay running with an unchanged restart count for `stability_seconds`
     (default 10). For `order-api`, `GET /health` must also answer 200 from a
     hardened probe container inside the lab network;
   - `business_recovered` — the target task works on the live lab: the
     verification test and the frozen regression suite of the **approved
     verification** run against the deployed service, and the request that
     failed (the reproduction manifest's input) is replayed `replay_runs`
     times (default 3); every replay must hit the same route and answer
     2xx/3xx without an exception. No replayable request → the stage fails.
   The control plane builds the bar from the approval's verification job
   (`tests`, `manifest`), so the live lab is held to what the approver saw.
   Knobs come from `target.repair_scope.lab_acceptance`.
2. **Stages stop at the first failure** and the runner then
   - uploads one `lab_acceptance` artifact (all stage reports and the service's
     log tail) and records its SHA-256 on the failed stage;
   - **recovers automatically**: redeploys the approved baseline commit (the
     state before this apply) and checks the `deployed` and `health_verified`
     stages again. Business checks are not repeated: the baseline still has the
     fault by definition. The recovery report is part of the result.
3. **Saga states** (`lab_applies`): `dispatched → deployed → health_verified →
   business_recovered`. Only `business_recovered` sets the patch to
   `applied_to_lab`. On failure the stages that passed are recorded, then
   `rollback_pending → rolled_back` (git rollback, ADR-0013). The stage reports,
   the recovery report and the attested artifact ids stay in
   `lab_applies.acceptance` and `patch.risk.lab_apply`. If the runner did not
   show the baseline healthy again, the rollback records
   `service_recovered=false` and audits `lab_apply.service_not_recovered`.
4. **Counting only attested results** (ADR-0015): a real result whose signed
   manifest was not verified, or whose report names another commit or
   service, is `acceptance_unproven` and handled as a failure. A simulated
   runner walks the stages but the saga ends in `simulated`, never
   `business_recovered`.
5. A pre-0003 `applied` saga is migrated to `deployed`: its only evidence was a
   running container.

## Alternatives considered

- **Separate runner jobs per stage.** More round trips and a window in which
  the lab runs an unaccepted patch with nobody watching; the recovery would
  need yet another job. Rejected: one job, ordered stages, one report.
- **Run the business checks from the control plane.** Needs a network path
  from the control plane into the lab network, which the deployment does not
  have (ADR-0007). Kept as a possible independent check (see ADR-0015).
- **Re-run business checks after recovery.** Meaningless: the baseline is the
  faulty commit.

## Consequences

- `LabApplyPatchParams.acceptance` is required; `RunnerResult.acceptance` is new.
- The runner needs `GHOSTTRACE_LAB_SERVICE_TOKEN` (the lab's
  `SUPPORT_SERVICE_TOKEN`) and the lab network name (`GHOSTTRACE_LAB_NETWORK`,
  default `ghosttrace-lab_lab-internal`); without the token the business stage
  fails closed.
- Behaviour against a real lab stack is RL-13 (NOT_RUN); the sequencing is
  unit-tested with a recorded docker stand-in, the saga with constructed
  results.
