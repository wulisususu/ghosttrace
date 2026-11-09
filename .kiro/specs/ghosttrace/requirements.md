# Requirements Document — GhostTrace

> **Provenance of this spec.** Reconstructed on 2026-11-09 in a Kiro session from
> the git history (`1f163e8` … `ee5f49f`), the PRD
> (`GhostTrace_PRD_v1.0_2026-11-08.md`), the project rules
> (`docs/project-rules.zh-CN.md`), the ADRs and `docs/plan/development-progress.md`.
> The code came first: every commit up to `732bb2e` was made with Claude Code
> before this spec existed; `fa3e29a` and `ee5f49f` were written in Kiro
> sessions (see `docs/kiro-usage.md`). This document records what was
> required and built. It is **not** evidence that the earlier work was
> spec-driven (see `docs/kiro-usage.md`).
>
> It replaces the 14-line EARS starter that Claude Code created in `f7fd655`.

## Introduction

GhostTrace is an evidence-driven failure diagnosis, reproduction and verified
repair lab for AI Agents. It ingests telemetry from a target agent system,
correlates failures into incidents, diagnoses them with deterministic rules
(optionally assisted by an LLM), reproduces them in an isolated lab, proposes a
unified-diff patch, verifies it with a before-fail / after-pass / regression
run, and applies it to a lab repository only after a human approval. Every
step is audited.

The first target is an AI Customer Support Agent (LangGraph + MCP + FastAPI +
PostgreSQL) in `examples/customer-support-agent/`, with the fault catalogue
GT-F001…F004 and GT-F006.

Hard constraints that shape every requirement:

- About 70 % of the core engine reuses real upstream code: LayerTrace
  `2c50073` (vendored) and AI Aegis `f95d5b8` (`ai-aegis==1.0.3`, called
  in-process). Upstream capabilities are never re-implemented.
- No fabrication: results distinguish real from simulated execution and use
  PASS / FAIL / NOT_RUN / BLOCKED.
- Fail closed; agents request actions and never approve them; no external side
  effects without the user's consent.

Roles: **viewer** (read), **operator** (diagnose, reproduce, patch, verify,
lab experiments, reject), **approver** (approve, apply to lab), **admin**,
**ingest** (telemetry tokens), plus scoped **runner** and **probe** credentials.

## Requirements

### Requirement 1 — Target registration and project scope (PRD FR-01)

**User Story:** As an operator, I want to register the agent system I am
diagnosing with its environment and allowed repair paths, so that GhostTrace
only reads and changes what I authorised.

#### Acceptance Criteria

1. WHEN an operator registers a target THEN the system SHALL store its kind (`langgraph` | `generic_otel`), environment (`lab` | `production`), code location, lab repository path and allowed repair paths, scoped to the caller's project.
2. IF an allowed-path entry is empty, `.`, absolute, contains `..` or a wildcard THEN the system SHALL refuse the registration.
3. WHEN any request reads project data THEN the system SHALL return only rows of the caller's project and SHALL answer `404` for rows of another project.
4. WHILE a target has not reported telemetry THEN the system SHALL NOT display it as healthy.

### Requirement 2 — Telemetry ingestion and redaction (PRD FR-02)

**User Story:** As an operator, I want spans, exceptions and task events from
the target collected into one evidence store without secrets, so that every
later conclusion can point at stored facts.

#### Acceptance Criteria

1. WHEN OTLP/HTTP traces (protobuf or JSON, optionally gzip) arrive at `/api/v1/otlp/v1/traces` THEN the system SHALL map them to the LayerTrace event contract (`span.ended`, `exception.recorded` with parsed stack frames, `http.request.failed`, `http.unavailable`, `tool.failed`, `dependency.connection_refused`).
2. WHEN LayerTrace-format task events arrive at `/api/v1/events:batch` or `/api/v1/telemetry/events` THEN the system SHALL accept them through the vendored LayerTrace `ingest_batch` and acknowledge accepted / duplicate / rejected counts.
3. WHEN an event is persisted THEN the system SHALL first apply LayerTrace `redact_attributes` and then AI Aegis `mask_sensitive_value`, removing prompts, completions, raw tool arguments, Authorization, Cookie and environment values, while keeping stack file paths and line numbers.
4. WHEN the same event is uploaded twice THEN the system SHALL store it once and report it as a duplicate.
5. WHEN an ingest request carries no valid ingest token THEN the system SHALL reject it with `401`.
6. WHEN events arrive late THEN the system SHALL associate them by occurrence time, not arrival time.

### Requirement 3 — Source health and instance identity (PRD FR-02, ADR-0012)

**User Story:** As an operator, I want to see how fresh each data source is and
which exact instance produced each event, so that missing data is never read as
success and a recreated container is never mistaken for the old one.

#### Acceptance Criteria

1. WHEN a source has not reported within its staleness window THEN the system SHALL mark it `degraded`, `stale` or `disconnected` and record a data gap.
2. WHEN instances are registered THEN the system SHALL identify a `ServiceInstance` by full container ID or `service.instance.id` plus start time; the same name SHALL NOT imply the same instance.
3. WHERE `GHOSTTRACE_IDENTITY_AUTHORITY=probe` THEN telemetry SHALL NOT self-register instances; its events SHALL be marked unresolved until the LayerTrace probe inventory names the instance, after which they SHALL be re-associated and projections recomputed.
4. WHEN an operator confirms an unresolved identity THEN the system SHALL require `Idempotency-Key` and SHALL audit the reassociation.
5. WHEN a container exit or OOM fact arrives for an instance with running tasks THEN the system SHALL mark those tasks `interrupted/inferred` (LayerTrace `task_interruption`).

### Requirement 4 — Incident correlation and workflow (PRD FR-03)

**User Story:** As an operator, I want related failures of one user task
grouped into one incident with a controlled lifecycle, so that I work on causes
rather than on scattered alerts.

#### Acceptance Criteria

1. WHEN alerts fire THEN the system SHALL aggregate them by LayerTrace `fingerprint_for` and SHALL correlate by explicit trace/task id before instance-and-window heuristics; causal scope SHALL follow only run and dependency edges (LayerTrace `association`).
2. WHEN GT-F001 is triggered THEN the API exception and the MCP/agent failure of the same task SHALL appear in one incident.
3. The workflow SHALL follow `detected → investigating → reproduced → patch_proposed → verifying → verified → awaiting_approval → resolved`, with exits to `insufficient_evidence`, `blocked`, `failed`, `cancelled`, and `resolved → investigating` when the same fingerprint fires again.
4. WHEN a transition is requested THEN the system SHALL apply it in a transaction with a `row_version` compare-and-set, write `incident_transitions` and an audit event, and SHALL reject transitions the state machine does not allow.
5. WHEN a simulated runner result arrives THEN the system SHALL NOT advance the workflow.
6. WHEN alerts recover THEN the system SHALL resolve the incident only after LayerTrace's recovery gate passes (all alerts recovered, stability window, sources not stale) AND new business-success evidence exists.

### Requirement 5 — Rule-based diagnosis (PRD FR-04)

**User Story:** As an operator, I want a deterministic diagnosis that cites
stored evidence and says what is missing, so that I can trust or reject it.

#### Acceptance Criteria

1. WHEN a diagnosis is requested THEN the system SHALL return `202` with a real job id and run the vendored LayerTrace `build_context` and `generate_revision` with rules R0–R4 (LayerTrace) and R10–R14 (GhostTrace, same evaluator interface and schema).
2. The rule loader SHALL validate rule YAML against LayerTrace's unmodified schema, refuse executable keys and bind each rule to a registered evaluator version.
3. WHEN a diagnosis is produced THEN it SHALL list supporting, contradicting and missing evidence by persisted evidence id and an assessment of `supported | partial | insufficient_evidence | contradicted`.
4. WHEN the input signature has not changed THEN the system SHALL NOT create a new revision; revisions SHALL be immutable and monotonic.
5. WHEN R10 matches a code exception THEN it SHALL locate the file, function and line inside the target's allowed paths; IF the location is outside them THEN it SHALL NOT be marked authorized.
6. WHEN R12 sees a persistent HTTP 503 THEN it SHALL classify it as service unavailability, never as a code bug.
7. WHEN data is missing or stale THEN the diagnosis SHALL be `insufficient_evidence` instead of a guessed cause.

### Requirement 6 — LLM-assisted root cause analysis (PRD FR-04)

**User Story:** As an operator, I want optional model hypotheses that are
checked against facts, so that a model can help without being able to invent
a root cause.

#### Acceptance Criteria

1. WHERE a model profile is configured and `MODEL_SEND_EXTERNAL` allows it THEN the system SHALL send only a minimal redacted context with untrusted text inside explicit delimiters and a size cap.
2. WHEN the model answers THEN the system SHALL validate the schema, that every cited evidence id exists for the incident, that file paths are inside the allowed scope and point to existing lines, and that the category agrees with the rules.
3. The model alone SHALL never produce `supported`; rejected hypotheses SHALL be kept with reasons.
4. WHEN no model is configured or the budget is exhausted THEN the system SHALL report `model_unavailable` and SHALL NOT substitute canned output.
5. The system SHALL enforce timeouts, bounded retries, a per-job token budget and a daily cost budget, and SHALL record usage without prompt or response content.

### Requirement 7 — Fault reproduction (PRD FR-05)

**User Story:** As an operator, I want the failure reproduced in an isolated
lab from a pinned manifest, so that I know the fault is real before fixing it.

#### Acceptance Criteria

1. WHEN a reproduction is requested THEN the system SHALL build a `ReproductionManifest` binding lab commit, lock digest, replayable request with seeded identity, expected failure signature, seed, steps, timeouts and at least 3 runs, and dispatch a typed `repro.run` job.
2. IF a POST request is to be replayed and the matching fault scenario does not declare `request.json_body` THEN the system SHALL refuse the manifest (`manifest_unavailable`).
3. WHEN results arrive THEN the system SHALL classify `reproduced | not_reproduced | flaky | blocked | inconclusive` and SHALL require exactly `runs` replays, a specific signature (HTTP status or exception type) and, for real results, an environment whose `source_commit` equals the manifest commit.
4. A replay SHALL match only if every field of the signature matches (status, exception type, route ignoring query and trailing `/`, top frame function and file by trailing path segments); an unreported field SHALL NOT match.
5. The fault oracle `expected.yaml` SHALL never be an input of RCA or patch generation and SHALL be excluded from the lab repository and images.

### Requirement 8 — Patch generation and diff policy (PRD FR-06)

**User Story:** As an operator, I want a minimal real diff inside the authorised
paths, so that I can review exactly what would change.

#### Acceptance Criteria

1. WHEN a patch is generated THEN the system SHALL produce a unified diff against the baseline commit in a throwaway worktree and SHALL persist diff, digest, files, stats, baseline SHA, model provenance, prompt version and rationale.
2. The diff policy SHALL refuse deletions, renames, binary changes, mode changes, symlinks, dependency changes, denied globs and oversize diffs, and SHALL allow new files only under `tests/`.
3. A path SHALL be in scope only by whole-segment comparison with an allowed entry (`src/service` does not cover `src/service_evil.py`), canonicalised with AI Aegis `secure_path_join`, without symlinks, and a real regular file; one source-scope policy SHALL serve diagnosis locations, RCA snippets, hypothesis validation, patch context, diff policy and target registration.
4. WHEN the patch context is built THEN files outside the scope or absent from the baseline SHALL be refused before anything reaches the model.
5. WHEN `git apply --check` fails THEN the system SHALL refuse the patch with a conflict error.
6. WHEN the AI Aegis `SkillScannerService` finds critical or high risk introduced by the patch THEN the patch SHALL be blocked.
7. WHEN the model output violates the policy THEN the system SHALL retry with validator feedback a bounded number of times; human patches SHALL pass the same gates.
8. WHEN no model is configured THEN `POST /diagnoses/{id}/patches` SHALL answer `409 model_unavailable`.

### Requirement 9 — Dual-track verification (PRD FR-07)

**User Story:** As an approver, I want proof that the fault existed before the
patch and is gone after it, with independent regressions, so that I only
approve fixes that were demonstrated.

#### Acceptance Criteria

1. WHEN a verification runs THEN the runner SHALL execute (A) the failure test and replays on the unpatched baseline, (B) the verification test and replays on the patched build, and (C) the frozen regression suite taken from the baseline.
2. The verdict SHALL be `PASSED` only if every baseline replay matches the signature, no patched replay matches, the patched replays do not fail in another way (5xx, exception or no response), all three reports exist and ran the selected tests, and the environment proves baseline commit, both `sha256` image digests, matching lock digest, resource limits and runner version.
3. IF any evidence is missing or replay indices are not exactly `0..runs-1` and `100..100+runs-1` THEN the verdict SHALL be `INCONCLUSIVE`; partial matches SHALL be `FLAKY`.
4. `verified=true` SHALL require `PASSED` and `execution_mode=real`, enforced also by a database CHECK constraint.
5. WHEN verification passes THEN the workflow SHALL move `verifying → verified → awaiting_approval`; otherwise back to `patch_proposed` with reasons.

### Requirement 10 — Approval, apply to lab and rollback (PRD FR-08)

**User Story:** As an approver, I want single-use, expiring approvals bound to
the exact patch and baseline, so that nothing reaches the lab without a current
human decision.

#### Acceptance Criteria

1. WHEN an approver approves THEN the system SHALL require the `approver` or `admin` role, a non-automated actor, an actor different from the patch author, the reviewed patch digest and version, a real verified verification, and a lab target.
2. The approval SHALL be bound to patch digest, version, target, baseline SHA and verification, SHALL expire after 15 minutes or 1 hour, and SHALL be consumed by at most one apply job; at most one active approval SHALL exist per patch.
3. WHEN apply-to-lab is requested THEN the system SHALL lock the patch row and refuse unless the patch is still `approved_for_lab`, an active unexpired approval matches the current digest and version, and the lab head equals the approved baseline; a changed baseline SHALL revoke the approval.
4. WHEN a patch is rejected THEN every active approval of that patch SHALL be revoked and audited in the same transaction, and the incident SHALL return to `patch_proposed`; IF an approval was already consumed by an apply THEN the rejection SHALL be refused (`apply_dispatched`).
5. WHEN apply succeeds THEN the system SHALL commit only to the authorised lab repository and dispatch `lab.apply_patch`; only an attested real result that passed all acceptance stages (criterion 11) SHALL mark the patch `applied_to_lab`, a simulated success SHALL be recorded as simulated only, and a failure SHALL roll the lab repository back to the baseline with recovery instructions.
6. Approval rows SHALL never be deleted; only status transitions (`active`, `consumed`, `expired`, `revoked`, `rejected`, `cancelled`) are allowed.
7. WHEN apply-to-lab is requested THEN the request transaction SHALL only consume the approval, record a `lab_applies` saga row and queue its first worker step; it SHALL NOT modify the lab repository, so a failed request leaves git unchanged (ADR-0013).
8. WHEN a saga step (commit, dispatch, rollback) is repeated after a crash THEN it SHALL inspect the lab HEAD first, adopt its own earlier commit (identified by trailer, parent and changed files) instead of committing again, and SHALL create at most one runner job per approval.
9. IF the lab HEAD moved before this apply committed THEN the saga SHALL be `aborted` with the approval revoked and the patch returned to `proposed`; IF the lab history is in a state the saga does not recognise THEN it SHALL be `needs_attention` and SHALL NOT rewrite it.
10. WHEN a saga step job is lost or failed THEN the reconciliation sweep SHALL queue it again, at most 5 times per step, and an approver SHALL be able to re-drive a `needs_attention` saga after fixing the repository; the live lab HEAD SHALL be compared with the recorded state on read.
11. WHEN the runner applies a patch to the lab THEN acceptance SHALL pass, in order, `deployed` (the one labelled container runs the image built from the applied commit), `health_verified` (Docker healthy, or stably running without a healthcheck, and `GET /health` 200 for the order API, within a timeout) and `business_recovered` (the approved verification's test, the frozen regression suite and replays of the failing request pass against the live lab); IF a stage fails THEN later stages SHALL NOT run, the failure evidence SHALL be uploaded and kept, the runner SHALL redeploy the approved baseline and report whether it is healthy again, and the saga SHALL roll the lab repository back (ADR-0014).

### Requirement 11 — Tool-execution security with AI Aegis (PRD FR-09, §11.3)

**User Story:** As a target owner, I want every tool call of the agent judged
at the execution point, so that injected instructions cannot trigger dangerous
actions.

#### Acceptance Criteria

1. WHEN the target agent calls a tool THEN the GhostTrace guard SHALL pass it through the AI Aegis pre-tool pipeline, the AI Aegis permission engine on `policies/tools.yaml`, and Guardian / community-rule detection as evidence.
2. WHEN the decision is `deny` THEN the tool handler SHALL NOT be invoked, proven by a side-effect sentinel; WHEN it is `ask` THEN a one-time human confirmation outside the model SHALL be required.
3. IF AI Aegis is unavailable THEN sensitive and destructive tools SHALL be denied, and read-only tools MAY degrade by explicit policy with `security_source_unavailable`.
4. WHEN untrusted content contains an injection THEN a following sensitive action SHALL be denied; GT-F004 SHALL execute the dangerous export 0 times over at least 3 injected and 3 benign samples.
5. WHERE `AEGIS_MODE=sidecar` THEN an unreachable sidecar SHALL be treated as fail-closed.
6. WHEN an agent repeats tool calls THEN R13 SHALL detect the loop with the AI Aegis immune matcher.
7. WHEN security events are exported THEN they SHALL be encoded by AI Aegis `siem_ocsf` (OCSF 1.3.0, class 1007) with empty `raw_data`.

### Requirement 12 — Remote lab runner and sandbox (PRD §11.2, ADR-0007)

**User Story:** As a lab owner, I want reproduction and verification to run on
a separate trusted host in hardened sandboxes, so that the control plane never
holds Docker rights and untrusted code cannot escape.

#### Acceptance Criteria

1. The control plane SHALL never connect to the lab host; the runner SHALL register with a secret, receive a scoped hashed credential (expiry, rotation, revocation) and pull typed jobs.
2. Job parameters SHALL be strictly typed with no shell strings, no git URLs and no Docker passthrough; results SHALL be validated before any state change, and a simulated runner SHALL NOT report real execution.
3. Claims SHALL check capability, allowed target and max concurrency; leases SHALL be heartbeated, cancellable and idempotently completed.
4. The sandbox SHALL run non-root with `--cap-drop ALL`, `no-new-privileges`, read-only root, noexec tmpfs, CPU / memory / PID limits, a per-job `--internal` network, and no Docker socket, HOME, SSH agent or credentials; secret-like environment variables SHALL be refused.
5. Mount sources SHALL be normalised, symlink-resolved, checked against a deny list (system paths, sockets, home directories, credential locations) and then against caller-given allow-listed roots.
6. The per-job PostgreSQL SHALL get a size-capped, non-root, `noexec` writable tmpfs for `PGDATA`, and seeding SHALL wait for a TCP `pg_isready` gate; every docker and git step SHALL check its exit code and tear down partial stacks.
7. WHEN a job ends THEN its work directory, worktrees, bundles and per-patch images SHALL be removed; a timed-out sandbox SHALL be removed by name.
8. A real (docker) runner SHALL be provisioned by an admin with its executor kind, capabilities, an explicit list of lab target ids and a pinned Ed25519 node public key; it SHALL enroll only by signing a single-use challenge with that key, and its capabilities and targets SHALL come from the provisioned record, never from its registration request. Only simulated runners MAY self-register, and only when explicitly enabled (ADR-0015).
9. WHEN a runner reports a real result THEN the system SHALL accept it only with a manifest signed by the pinned node key that binds runner, job, kind, lease attempt, target, payload digest, lease, result digest and the uploaded artifacts; IF any binding or the signature fails THEN the result SHALL be refused (`attestation_invalid`) and audited.
10. `execution_mode=real` alone SHALL NOT be treated as evidence: a verification SHALL be `verified`, a reproduction SHALL advance the workflow, and an apply SHALL be accepted only when the job's manifest was verified. The system SHALL describe this as a signed self-report, not hardware attestation.

### Requirement 13 — Fault Lab (PRD §7.1, ADR-0005)

**User Story:** As an operator, I want to inject catalogued faults into labelled
lab containers with a deadline, so that experiments cannot outlive their
purpose or touch unrelated resources.

#### Acceptance Criteria

1. Faults SHALL act only on containers labelled `ghosttrace.lab=true` with a service label, addressed by full container ID.
2. WHEN an experiment starts THEN the system SHALL snapshot the baseline, allow one live experiment per target (serialised by a row lock on the target, and refused while an apply-to-lab is in flight), cap the TTL per scenario, and commit code and config faults to the lab repository in a worker step (criterion 5).
3. WHEN the deadline passes THEN the watchdog sweep SHALL restore the fault; restore SHALL be idempotent, and a failed restore SHALL become `restore_failed` with manual steps.
4. WHEN a scenario needs a real model (GT-F006) and none is configured THEN the scenario SHALL report not ready and SHALL refuse to start.
5. WHEN an inject or restore is requested (manually, by the TTL watchdog or after a failed injection) THEN the request transaction SHALL only record the intent and queue a worker step (ADR-0016); the worker SHALL commit to the lab repository one step per transaction, with `GhostTrace-Lab-Experiment` and `GhostTrace-Lab-Step` trailers.
6. WHEN a fault or restore step is repeated after a crash THEN it SHALL adopt its own earlier commit instead of committing again; IF the lab repository moved past the fault with a tree that differs from the baseline THEN the restore SHALL stop in `needs_attention` and SHALL NOT overwrite those commits.
7. Runner results for inject and restore SHALL only update the database and SHALL be ignored when they belong to another job or arrive after the saga moved on; a reconciliation sweep SHALL re-queue lost steps at most 5 times per step.

### Requirement 14 — API, authentication and job queue (PRD §10)

**User Story:** As an integrator, I want a typed, authenticated REST API with
asynchronous jobs, so that the console and scripts use the same guarded paths.

#### Acceptance Criteria

1. All endpoints SHALL be under `/api/v1/`, described by the generated OpenAPI document, and errors SHALL use `error.code`, `error.message`, `request_id`, `details`.
2. The system SHALL accept Bearer tokens or signed sessions with CSRF; token actor ids and secrets SHALL be unique, parsed at startup in every environment, and a session SHALL be bound to one credential id and use that token's current roles.
3. Critical write endpoints SHALL require `Idempotency-Key` and replay the stored response for the same key and body.
4. Request bodies SHALL be limited by received bytes (not only `Content-Length`), and requests SHALL be rate-limited and paginated with a maximum page size.
5. Long work SHALL run on a PostgreSQL lease queue (`FOR UPDATE SKIP LOCKED`, heartbeat, lease timeout, retry limit, dead letter, cancel, idempotent terminal state) and return `202` with the job id.

### Requirement 15 — Web console (PRD FR-10)

**User Story:** As an operator, I want an English (with Chinese option) console
showing real data with its source and execution mode, so that I can follow and
act on the repair loop.

#### Acceptance Criteria

1. The console SHALL use types generated from `docs/api/openapi.json` and show only numbers served by the API.
2. Every screen SHALL have loading, empty and error states (with request id), and every simulated runner result SHALL carry a `SIMULATED` badge.
3. Side-effecting buttons SHALL require two-step confirmation, a fresh `Idempotency-Key`, the CSRF header and the needed role.
4. The UI SHALL default to English, offer Chinese, translate statuses and rule titles but never IDs, code or paths, and fail the build when a dictionary key is missing.
5. Layouts SHALL not scroll horizontally at 375 px width and SHALL be usable at 1440 px.

### Requirement 16 — Audit (PRD FR-11, §11.5)

**User Story:** As an auditor, I want an append-only, verifiable record of who
did what, so that tampering with history is detectable.

#### Acceptance Criteria

1. Every incident transition, diagnosis, lab experiment, patch, verification, approval, apply, runner registration / claim / result and identity reassociation SHALL write an audit event to a SHA-256 hash chain adapted from AI Aegis, serialised by a PostgreSQL transaction lock. (PRD FR-11 also lists login and export; neither is audited yet — see tasks 17.2.)
2. WHEN `GET /api/v1/audit/integrity` is called THEN the system SHALL recompute the chain and report the first tampered sequence number, together with its scope (surviving rows, unkeyed hash).
3. Retention SHALL follow LayerTrace defaults, keep summaries of expired evidence marked `source_expired`, and keep diagnoses referenced by patches or reproductions (ADR-0011).

### Requirement 17 — Upstream reuse, provenance and honesty (project rules §2, §5, §6)

**User Story:** As the project owner, I want reused upstream code to run for
real and be labelled, and every result to state how it was obtained, so that
nothing in the project overstates what was built or verified.

#### Acceptance Criteria

1. Vendored LayerTrace files SHALL be imported verbatim in one commit and adapted in a separate commit, listed in `UPSTREAM.md` with upstream path, commit and SHA-256, and their upstream tests SHALL pass.
2. Every core module SHALL carry `Provenance` (and `Upstream` where applicable) headers; `scripts/reuse_ledger.py --check` SHALL enforce them and report the upstream share for the whole tree and the core scope.
3. Results SHALL use `PASS / FAIL / NOT_RUN / BLOCKED` (verification also `INCONCLUSIVE / FLAKY`); `NOT_RUN` SHALL never count as PASS; anything needing Docker or a real model that has not run SHALL be listed in `docs/plan/remote-lab-pending.md` and `docs/limitations.md`.
4. CLI commands that need a lab SHALL print `NOT_RUN` and exit non-zero instead of pretending to succeed.
5. Secret scanning and dependency audits (`pip-audit`, `pnpm audit`) SHALL run in CI.
