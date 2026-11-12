# Design Document — GhostTrace

> **Provenance of this spec.** Reconstructed on 2026-11-09 in a Kiro session from
> the code and git history (`94c8659` … `35b2d28`). It describes the design as
> built; the code predates it (see the note in `requirements.md`). The fuller
> Chinese description is `docs/architecture.zh-CN.md`; decisions are in
> `docs/adr/0001…0012`; the reuse ledger is `docs/upstream-integration.md`.

## Overview

GhostTrace has a trusted **control plane** (API + worker, PostgreSQL) and a
separate **lab host** that runs a pull-based **runner** and the target stack.
The control plane holds no Docker rights and never connects to the lab host
(ADR-0007). The target system is treated as an untrusted data source.

Design principles carried through every component:

1. **Upstream first.** LayerTrace modules are vendored into
   `src/ghosttrace/_vendor/layertrace/` (verbatim commit, then a mechanical
   adaptation commit, ADR-0002) and run on GhostTrace models through shims.
   AI Aegis is the pinned dependency `ai-aegis==1.0.3`, byte-identical to
   upstream `f95d5b8` for every reused module (ADR-0003), called in-process.
2. **Evidence or nothing.** Conclusions reference persisted evidence ids;
   missing data produces `insufficient_evidence` / `INCONCLUSIVE`, never a guess.
3. **Real vs simulated is a data field**, checked by code and by database
   constraints, and simulated results never advance the incident workflow.
4. **Fail closed** on every security dependency.
5. **Humans approve, agents request.** Approvals are separate rows bound to
   exact artefacts and consumed once.

## Architecture

```mermaid
flowchart LR
  subgraph Target["Lab target (untrusted data source)"]
    AG[LangGraph agent<br/>+ ToolGuardMiddleware]
    MCP[Order MCP server]
    API[Order API] --> DB[(Lab PostgreSQL)]
    AG --> MCP --> API
  end

  subgraph CP["Control plane (trusted)"]
    ING[Ingestion<br/>OTLP + LayerTrace events]
    INC[Incidents + workflow]
    DIA[Diagnosis<br/>LayerTrace revision + R0–R4, R10–R14]
    RCA[RCA (optional LLM)<br/>+ deterministic validator]
    REP[Reproduction manifests]
    PAT[Patch generator + diff policy]
    VER[Verification verdict]
    APR[Approval + apply-to-lab]
    LAB[Fault Lab experiments]
    Q[(PostgreSQL<br/>lease job queue)]
    AUD[(Audit hash chain)]
    WEB[Web console]
  end

  subgraph Host["Lab host"]
    RUN[Runner agent<br/>Docker / Fake executor]
    PRB[Container probe<br/>read-only socket proxy]
  end

  AG -- tool decision --> SEC[AI Aegis provider<br/>in-process or sidecar]
  AG & MCP & API -- OTLP / task events --> ING
  PRB -- inventory / events --> ING
  ING --> INC --> DIA --> RCA
  DIA --> REP --> Q
  PAT --> Q
  VER --> Q
  APR --> Q
  LAB --> Q
  RUN -- claim / heartbeat / complete (pull) --> Q
  WEB --> CP
  INC & DIA & PAT & VER & APR & LAB -.-> AUD
```

### GT-F001 end-to-end flow

```mermaid
sequenceDiagram
  participant Op as Operator
  participant CP as Control plane
  participant R as Runner (lab host)
  participant Ap as Approver
  Op->>CP: POST /lab/experiments {GT-F001}
  CP->>CP: record intent + outbox step (no git in the request, ADR-0016)
  CP->>CP: worker: commit fault (trailers), job lab.inject_fault
  R->>CP: claim → inject → complete
  Note over CP: target raises KeyError → OTLP → events → alert → incident (detected)
  Op->>CP: POST /incidents/{id}/diagnoses (202)
  CP->>CP: worker: build_context → generate_revision → R10 file/line (supported)
  Op->>CP: POST /incidents/{id}/reproductions (202)
  R->>CP: repro.run ≥3 replays → reproduced
  Op->>CP: POST /diagnoses/{id}/patches[/manual]
  CP->>CP: worktree + git apply --check + diff policy + Aegis scanner
  Op->>CP: POST /patches/{id}/verifications (202)
  R->>CP: verify.run before / after / regression + environment proof
  CP->>CP: verdict() → PASSED + real → verified → awaiting_approval
  Ap->>CP: POST /patches/{id}/approvals (digest, version)
  Ap->>CP: POST /patches/{id}/apply-to-lab
  CP->>CP: lock patch, check approval + baseline, consume, outbox step (ADR-0013)
  CP->>CP: worker: commit patch (trailers), job lab.apply_patch
  R->>CP: lab.apply_patch: deployed → health_verified → business_recovered (signed) → applied_to_lab
  Note over CP: business-success span + LayerTrace recovery gate → resolved
```

## Components and Interfaces

| Component | Location | Provenance | Responsibility |
|---|---|---|---|
| Ingestion | `ingestion/otlp.py`, `service.py`, `redact.py`, `sources.py` | original + LayerTrace `ingest_batch`, `redact_attributes`, inventory, task projection; AI Aegis masking | OTLP → event contract, two-stage redaction, topology, freshness, data gaps |
| Identity / probe | `api/routers/probes.py`, `api/routers/identities.py` | adapted LayerTrace `api/probes.py`, vendored `probe_service.py`, `unresolved.py` | probe inventory, identity authority, unresolved identities |
| Incidents | `incidents/detection.py`, `workflow.py`, `loops.py` | LayerTrace `process_event_alerts`, `fingerprint_for`, `can_recover` + original workflow | alerting, correlation, CAS state machine, recovery |
| Diagnosis | `diagnosis/engine.py`, `diagnosis/evaluators/r10…r14` | LayerTrace context / revision / evidence / rule loader, R0–R4; GhostTrace evaluators on the same interface | revisions, candidates, assessment, code location |
| RCA | `rca/llm.py`, `context.py`, `validator.py`, `service.py` | original | OpenAI-compatible provider with budgets, redacted context, validator, fusion |
| Source scope | `security/source_scope.py` | original, calls AI Aegis `secure_path_join` | one segment-wise path policy for every reader and writer of target source |
| Reproduction | `reproduction/manifest.py`, `scenarios.py`, `service.py` | original | manifest, scenario loader, signature matching, classification |
| Repair | `repair/diff.py`, `workspace.py`, `risk.py`, `generator.py` | original + AI Aegis `SkillScannerService` | diff parser / policy, worktrees, risk, LLM / manual patches |
| Verification | `verification/service.py` | original | jobs, `VerificationExpectation`, `evidence_gaps()`, pure `verdict()` |
| Approval | `approval/service.py` | adapted AI Aegis JIT grants | decide, reject, cancel, expire, apply-to-lab, apply result |
| Fault Lab | `lab/experiments.py`, `lab/repository.py` | adapted LayerTrace scenario executor; saga original (ADR-0016) | experiments, TTL, watchdog, inject/restore saga with outbox steps, lab git repository |
| Runner | `runner/protocol.py`, `dispatch.py`, `registry.py`, `agent.py`, `executors/docker.py`, `executors/fake.py` | original (label gate from LayerTrace `real_lab`) | typed jobs, credentials, leases, hardened sandbox |
| Security | `security/aegis.py`, `policy.py`, `sidecar.py`, `aegis_engine.py`, `ocsf.py`, `sdk/guard.py` | AI Aegis pre-tool pipeline, permission engine, Guardian, community rules, immune matcher, `siem_ocsf`, vendored SDK core | tool decisions, fail-closed degrade, OCSF export |
| Jobs / worker | `jobs/queue.py`, `worker/*` | original queue; LayerTrace worker loop and `retention.py` adapted | lease queue, handlers, periodic sweeps, retention |
| API | `api/app.py`, `auth.py`, `errors.py`, `idempotency.py`, `routers/*` | LayerTrace auth / session / errors / pagination adapted | REST `/api/v1`, sessions + CSRF, idempotency, limits |
| Audit | `audit/chain.py` | adapted AI Aegis audit chain | append + verify |
| Console | `apps/web/` | original | React + TypeScript, generated OpenAPI types, EN / 中文 |

Domain ports (`domain/ports.py`): `TelemetryProvider`, `IncidentRepository`,
`DiagnosisEngine`, `SecurityProvider`, `LLMProvider`, `LabRunner`,
`FaultInjector`, `PatchGenerator`, `PatchVerifier`, `ApprovalService`. Wiring
lives in `wiring.py` and `composition.py`; tests replace only the model vendor
and Docker.

### Runner job kinds

`repro.run`, `verify.run`, `lab.inject_fault`, `lab.restore_fault`,
`lab.apply_patch`, `lab.health_check`. Parameters are typed models in
`runner/protocol.py`; results (`RunnerResult` with `RunOutcome`,
`TestRunReport`, `EnvironmentReport`, `LabAcceptanceReport`) are validated before hooks registered
with `@on_result(kind)` change state.

### Runner identity and attested results (ADR-0015)

Real runners are provisioned by an admin (`POST /runners`: executor kind,
capabilities, lab target ids, pinned Ed25519 node public key) and enroll by
signing a single-use challenge; only simulated runners may self-register, and
only when enabled. A real result is accepted only with a manifest signed by the
node key and bound to runner, job, lease attempt, target, payload digest, lease,
result digest and the uploaded artifacts' SHA-256 (`runner/attestation.py`);
the verified record is stored on `jobs.attestation`. Domain hooks use
`is_attested(job)`, never `execution_mode` alone. This is a signed self-report:
it identifies the node and detects tampering, it does not prove the host ran
what it reports (no hardware attestation).

## Data Models

PostgreSQL 16, JSONB, Alembic migrations `0001_initial_schema`, `0002` (`lab_applies`), `0003` (runner identity, attestation, acceptance) (control-plane
database separate from the lab database, ADR-0008). Main entities follow PRD
§9.1: `Project`, `Target`, resources / relationships (LayerTrace inventory),
`TaskRun`, `Event` (PRD "Observation"), `Evidence` (PRD "EvidenceRecord"), `Alert`, `Incident`,
`IncidentTransition`, `Diagnosis`, `Reproduction`, `PatchCandidate`,
`VerificationRun`, `SecurityEvent`, `Approval`, `LabExperiment`, `Job`,
`Runner`, `AuditEvent`, `IdempotencyRecord`.

Integrity rules enforced in the schema:

- `verification_runs`: `CHECK (verified = false OR (result = 'PASSED' AND execution_mode = 'real'))`.
- `approvals`: partial unique index — one `active` approval per patch.
- `patch_candidates`: unique `(diagnosis_id, version)`; status in PRD §10.1 `PatchStatus`.
- `audit_events`: unique `seq`, `prev_hash`, `row_hash`.

### Patch and approval states

```mermaid
stateDiagram-v2
  [*] --> proposed: policy OK
  [*] --> failed: policy violation
  proposed --> approved_for_lab: approve (real verified)
  proposed --> rejected: reject
  proposed --> superseded: newer version
  approved_for_lab --> proposed: approval cancelled / expired
  approved_for_lab --> rejected: reject (revokes active approval, same tx)
  approved_for_lab --> applied_to_lab: attested apply reached business_recovered
  approved_for_lab --> failed: apply job failed (lab repo rolled back)
```

Approval statuses: `active → consumed` (apply), `active → expired` (sweep or
apply-time check), `active → revoked` (baseline changed, or patch rejected),
`active → cancelled`; a reject decision is stored as `rejected`. Rows are never
deleted.

Concurrency: patch decisions use a status- and `row_version`-predicated
`UPDATE` (the AI Aegis JIT gate). `reject_patch()` and `apply_to_lab()` both
re-read the patch with `SELECT … FOR UPDATE`, so a rejection and an apply
serialise on the patch row (added in `35b2d28`).

### Apply-to-lab saga (ADR-0013)

```mermaid
stateDiagram-v2
  [*] --> requested: request tx (approval consumed + outbox step job; no git)
  requested --> committed: worker: git commit with trailers, or adopt own commit
  requested --> aborted: HEAD moved, no own commit (approval revoked, patch proposed)
  requested --> needs_attention: foreign uncommitted change / history moved past own commit
  committed --> dispatched: worker: runner job (idempotency key apply:<approval>)
  dispatched --> deployed: attested report: built image runs (ADR-0014)
  deployed --> health_verified: Docker healthy / stable, GET /health 200
  health_verified --> business_recovered: verification + regression + replays pass (patch applied_to_lab)
  dispatched --> simulated: runner simulated success
  dispatched --> rollback_pending: runner failure or unattested / incomplete report
  deployed --> rollback_pending: health stage failed (runner redeployed baseline)
  health_verified --> rollback_pending: business stage failed (runner redeployed baseline)
  rollback_pending --> rolled_back: worker: restore tree, or adopt own rollback commit
  rollback_pending --> needs_attention: HEAD moved since the failed apply
  needs_attention --> requested: approver re-drive after manual fix
```

Each worker step locks the `lab_applies` row, looks at the lab HEAD, acts, and
commits on its own. The reconciliation sweep re-queues a step whose job is
missing or terminal (at most 5 attempts per step).

## Error Handling

- Error body `{"error": {"code", "message", "request_id", "details"}}` from the
  adapted LayerTrace `errors.py`; domain errors (`ApprovalError`,
  `PatchRefused`, `VerificationRefused`, `StackError`) carry a stable code and
  HTTP status.
- Refusals are explicit codes, for example `model_unavailable`,
  `insufficient_evidence`, `manifest_unavailable`, `verification_required`,
  `separation_of_duties`, `invalid_patch_state`, `baseline_changed`,
  `apply_dispatched`, `apply_conflict`, `database_not_ready`.
- Security dependencies fail closed: AI Aegis unavailable → sensitive tools
  denied; sidecar unreachable → deny; missing verification evidence →
  `INCONCLUSIVE`; missing environment proof in reproduction → `inconclusive`.
- When apply-to-lab is refused, revocation / expiry bookkeeping is still
  committed; when a lab apply fails, the lab repository is restored to the
  approved baseline with recovery instructions; a failed fault restore becomes
  `restore_failed` with manual steps.

## Testing Strategy

| Suite | Location | What it proves |
|---|---|---|
| Upstream | `tests/upstream/layertrace/` | ported LayerTrace unit tests pass on the vendored code |
| Unit | `tests/unit/` | diff policy, source scope, redaction, verdict matrix, replay fidelity, sandbox mount policy and Docker argument builders, auth sessions, deploy boundaries |
| Integration | `tests/integration/` | real PostgreSQL (pgserver): ingestion, incidents, diagnosis, RCA (fake model endpoint), reproduction / patch, runner protocol, approval / lab, retention, probe, OCSF, sessions, body limit |
| Contract | `tests/contracts/` | LayerTrace live adapter against LayerTrace's published response models (mocked transport) |
| Target | `examples/customer-support-agent/tests/` | Order API, MCP, agent with scripted model, guard sentinel |
| Security | marker `security` | deny-means-not-executed, path escape, fail closed, secret masking, approval abuse |
| Console | `apps/web/src/__tests__/` | client, components, pages, i18n dictionary completeness |

Real runner results are fed to the result hooks directly in integration tests;
those are code-path tests, not claims that a sandbox ran. Everything that needs
Docker or a real model is tracked as RL-01…RL-15 in
`docs/plan/remote-lab-pending.md`, the source of truth for lab-host results
(EC2 lab host since 2026-11-09; state of 2026-11-12: PASS RL-01, 02, 03, 07, 08, 09, 10,
11, 13, 14; PARTIAL RL-06, 15; NOT_RUN RL-04, 05, 12). Code acceptance is
the remote GitHub Actions run (adopted in `2e144bf`), not a local run.
