# Implementation Plan — GhostTrace

> **Provenance of this spec.** Reconstructed on 2026-11-09 in a Kiro session from
> the git history. Tasks are listed in the order they were committed; each
> names its commit. Tasks up to `2a65ff2` were implemented with Kiro IDE
> before this spec existed; `ec39b8a`, `35b2d28` and the P1-03 work were done in
> later Kiro sessions (see `docs/kiro-usage.md`).
>
> **Status rules.** `[x]` = the code and its Docker-free tests are in the named
> commit; the test count is the one recorded in that commit or in
> `docs/plan/development-progress.md` (Linux, Python 3.12, PostgreSQL 16 via
> pgserver), not re-run for this spec. `[ ]` = open, NOT_RUN or BLOCKED.
> Behaviour that needs a Docker host or a real model is a separate RL task. It
> is checked only when `docs/plan/remote-lab-pending.md` (the source of truth
> for lab-host results) records it as PASS. A PARTIAL item is split into a
> checked part (what ran) and an unchecked part (what did not).
>
> **Last synchronised with `remote-lab-pending.md`:** 2026-11-26, `main` = `8bd5777`
> (PASS RL-01, 02, 03, 04, 06, 07, 08, 09, 10, 11, 13, 14, 15; NOT_RUN RL-05, 12; RL-04 PASS on 2026-11-26 (D2),
> the release version `336aff8` (code `8bd5777`) is deployed since 2026-11-26, `docs/evidence/deploy-2026-11-26/`;
> final smokes on it 3/3 PASS: GT-F004 6/6, GT-F001 and GT-F002 STRICT_PASS, `docs/evidence/final-smokes-2026-11-26/`).

## M0 — Engineering base and upstream vendoring

- [x] 1. Vendor LayerTrace and set up the workspace
  - [x] 1.1 Import LayerTrace sources and upstream unit tests verbatim (`94c8659`, `8ab44dd`; LayerTrace `2c50073`)
    - _Requirements: 17.1_
  - [x] 1.2 Adapt imports, provenance headers and shims mechanically with `scripts/vendor_layertrace.py` (`5fbc864`; 119 upstream tests pass)
    - _Requirements: 17.1, 17.2_
  - [x] 1.3 uv workspace (engine + support target), `uv.lock`, `ai-aegis==1.0.3`, settings with LayerTrace-compatible thresholds, portable DB models (`7df3821`)
    - _Requirements: 17.1_
  - [x] 1.4 Alembic `0001` generated on real PostgreSQL, PG/SQLite migration tests, ADR-0001…0010, LICENSE / NOTICE / THIRD_PARTY_NOTICES, Makefile, CI, `.kiro` starter, reuse ledger and secret scan (`9119564`; 119 + 3 tests)
    - _Requirements: 17.2, 17.5_

## M1 — Customer Support Agent target

- [x] 2. Build the lab target (`51b8709`; 18 target tests, suite 140)
  - [x] 2.1 Order API with ownership checks, refund intents + confirmation token, idempotency, simulated refunds; schema migrations and idempotent seed
  - [x] 2.2 Order MCP server (MCP SDK 2.x) with injected trace context and customer identity; `export_customer_data` sentinel tool
  - [x] 2.3 LangGraph agent with `ToolGuardMiddleware`, OTel across services, LayerTrace task events, `model_unavailable` degradation
  - [x] 2.4 AI Aegis security provider and `policies/tools.yaml` pulled forward from M4
    - _Requirements: 11.1, 11.2, 11.3_
- [x] 2.5 Run the agent against a real OpenAI-compatible model — PASS (RL-03, `deepseek-flash`, 2026-11-09; host fixes `41fa34d`, `f017e09`, `8f0b508`)
  - _Requirements: 6.1_

## M2 — Telemetry ingestion, API core, incident core

- [x] 3. Ingestion and API core (`7692628`; suite 152)
  - [x] 3.1 OTLP/HTTP (protobuf, JSON, gzip) → LayerTrace event contract; `/events:batch` and `/telemetry/events` through vendored `ingest_batch` and `apply_task_events`
    - _Requirements: 2.1, 2.2, 2.4, 2.6_
  - [x] 3.2 Two-stage redaction (LayerTrace `redact_attributes` + AI Aegis `mask_sensitive_value`), file/line kept
    - _Requirements: 2.3_
  - [x] 3.3 Topology auto-registration, observed `depends_on`, source freshness and data gaps
    - _Requirements: 3.1, 3.2_
  - [x] 3.4 API core: error body, role auth adapted from LayerTrace, sessions + CSRF, idempotency, request ids, rate and body limits
    - _Requirements: 14.1, 14.2, 14.3, 14.4_
  - [x] 3.5 Incident detection on LayerTrace `process_event_alerts` with R10–R14 types, trace correlation, workflow CAS + transitions, audit hash chain with verifier
    - _Requirements: 4.1, 4.2, 4.3, 4.4, 16.1, 16.2_

## M3 — LayerTrace integration and rule diagnosis

- [x] 4. Diagnosis core (`40c47d0`; suite 164)
  - [x] 4.1 Vendored `build_context`, `generate_revision`, `rule_loader`, R0–R4, `effective_topology`, `persist_event_evidence` on GhostTrace data
    - _Requirements: 5.1, 5.2, 5.4_
  - [x] 4.2 Rules R10–R14 (YAML on the unmodified LayerTrace schema, evaluators on its interface); assessment, hypotheses, authorized code location
    - _Requirements: 5.3, 5.5, 5.7_
  - [x] 4.3 LayerTrace live adapter validated with LayerTrace's response models; `POST /integrations/layertrace/sync`
  - [x] 4.4 Lease job queue (`SKIP LOCKED`), worker, `POST /incidents/{id}/diagnoses` (202), lab repository and GT-F001 fault patch; GT-F001 diagnosis points at the exact faulty line
    - _Requirements: 14.5_
- [x] 4.5 Connect the adapter to a running LayerTrace control plane — PASS on the lab host 2026-11-26 (RL-04, D2, `docs/evidence/rl04-2026-11-26-d2/`); VPS rehearsal 2026-11-25 (`docs/evidence/rl04-2026-11-25/`, spec `layertrace-live-acceptance`)

## M4 — AI Aegis security integration

- [x] 5. Security boundary (`d32121c`, `c315699`, `4a290fd`; suite 187)
  - [x] 5.1 Vendor the AI Aegis SDK shared core byte-identical with provenance header
  - [x] 5.2 In-process provider (pre-tool pipeline, permission engine, Guardian, community rules), injection fusion rule, fail-closed degrade
    - _Requirements: 11.1, 11.3, 11.4_
  - [x] 5.3 Sidecar provider against AI Aegis' real `runtime_pipeline` route over real HTTP; unreachable → fail closed; upstream vocabulary mismatch documented
    - _Requirements: 11.5_
  - [x] 5.4 R13 loop detection with the AI Aegis immune matcher; `security/decide`, `security/scan` APIs; GT-F004 3 injected + 3 benign, export executed 0 times (sentinel)
    - _Requirements: 11.2, 11.4, 11.6_
- [ ] 5.5 Run the AI Aegis sidecar as a container (`AEGIS_MODE=sidecar`) — NOT_RUN (RL-05)

## M5–M6 — Incident center and rule coverage

- [x] 6. Severity, GT-F003 and per-rule diagnoses (`4b1f696`; suite 192)
  - [x] 6.1 Severity changes with CAS and audit
  - [x] 6.2 GT-F003 service-layer HTTP 503 via an expiring lab fault file (adapted from LayerTrace's tool-server `active_fault`)
  - [x] 6.3 End-to-end diagnosis tests for R11, R12 (never a code bug), R13, R14 (`executed=false`)
    - _Requirements: 5.6, 11.6_

## M7 — LLM-assisted RCA

- [x] 7. RCA with deterministic validation (`27dacf7`; suite 197, fake OpenAI-compatible endpoint)
  - [x] 7.1 Provider profiles, `MODEL_SEND_EXTERNAL`, timeouts, retries, token and daily cost budgets, usage rows without content
    - _Requirements: 6.1, 6.5_
  - [x] 7.2 Redacted, delimited context with authorized snippets; validator for evidence ids, paths, lines, category; fusion keeps rules authoritative
    - _Requirements: 6.2, 6.3, 6.4_
- [x] 7.3 RCA against a real model: first call returned nothing (`finish_reason=length` at 1200 tokens), fixed in `b0bde3d` (4000 tokens); a read-only trial then gave 2 hypotheses, the in-scope one accepted and the out-of-scope one rejected (RL-15)
- [x] 7.4 LLM-assisted diagnosis inside a full real loop (writes a diagnosis that feeds the patch) — PASS 2026-11-23 to 2026-11-25 (RL-15): diagnosis `rules_and_llm` (LLM agrees with the rules) → LLM patch → real verification → owner approval → apply `business_recovered` in GT-F001 runs 3–6, 8–11 and `ai-smoke-1`, and GT-F002 run 4 and `mcp-smoke-1`. Earlier: FAIL in both full runs on 2026-11-12 (no answer at 4000 tokens, rules fallback); standalone 4/5 then 5/5 after `llm-rca-empty-output-fix` (2026-11-20)
  - _Requirements: 6.1, 6.2, 6.3_

## M8–M9 — Reproduction and patch generation

- [x] 8. Fault catalogue and reproduction (`5a8a426`; suite 216)
  - [x] 8.1 GT-F001…F004, F006 packages; `expected.yaml` oracle excluded from the lab repo; frozen regression suite
    - _Requirements: 7.5_
  - [x] 8.2 Runner protocol (typed, no shell), manifests, fault samples, result classification; simulated runs never prove anything
    - _Requirements: 7.1, 7.3, 12.2_
- [x] 9. Patch generation (`5a8a426`)
  - [x] 9.1 Strict unified-diff parser and policy, throwaway worktrees with `git apply --check`
    - _Requirements: 8.1, 8.2, 8.5_
  - [x] 9.2 AI Aegis skill-scanner risk on introduced code; LLM generation with validator-feedback retries; manual patches through the same gates
    - _Requirements: 8.6, 8.7, 8.8_
- [x] 9.3 LLM patch generation against a real model through the same gates up to a real verification (RL-15): v1 failed real verification (renamed a public field), v2 `verified=true`, attested
- [x] 9.4 Feed failed real verifications back into regeneration (`b0bde3d`, prompt `patch-v2`, integration test); read-only trial with feedback correct 3/3
  - _Requirements: 8.7_
- [x] 9.5 Approve and apply an AI-generated patch to the lab (`business_recovered`) — PASS first on 2026-11-13 (RL-15 run 2; owner approval; incident `resolved`; `docs/evidence/lab-2026-11-12/ai-2.json`); runner fixes `1f6a566`, `823ca1c` found while restoring afterwards. Since then on GT-F001 runs 3–6, 8–11, `ai-smoke-1` and GT-F002 run 4, `mcp-smoke-1` (2026-11-23 to 2026-11-25)
  - _Requirements: 8.1, 10.5_

## M10–M11 — Verification engine and remote runner

- [x] 10. Verification (`0ac2449`; suite 229)
  - [x] 10.1 Dual-track jobs, pure `verdict()`, `verified` only for real PASSED (DB CHECK); workflow moves
    - _Requirements: 9.1, 9.4, 9.5_
- [x] 11. Remote runner (`0ac2449`)
  - [x] 11.1 Registration secret → scoped hashed credential (expiry, rotation, revoke); claim with capability / target / concurrency checks; leases, cancel, idempotent completion, redacted artifacts, lab-repo bundles, offline sweep
    - _Requirements: 12.1, 12.2, 12.3_
  - [x] 11.2 Runner agent (reconnect with back-off, lease-loss abandonment); `FakeLabExecutor`; `DockerLabExecutor` argument builders unit-tested
    - _Requirements: 12.4_
- [x] 11.3 Docker runner: one real GT-F001 loop — reproduction 3/3, verification before-fail / after-pass / regression `verified=true`, attested (RL-06; host fixes `84a136d`, `b6667bc`)
  - _Requirements: 7.1, 9.1, 9.2_
- [x] 11.4 GT-F001 5/5 on the Docker runner (PRD §13.4) — PASS 2026-11-25 (RL-06): strict closed loops runs 8–11 (2026-11-23, `docs/evidence/lab-2026-11-23/`) and `ai-smoke-1` (2026-11-25, `docs/evidence/lab-2026-11-25/`), all 10 strict checks each

## M12 — Approval, apply to lab, Fault Lab

- [x] 12. Approval and apply (`48a0d07`; suite 237)
  - [x] 12.1 Approvals adapted from AI Aegis JIT: bounded, single-use, bound to digest / version / target / baseline / verification; separation of duties; real verified verification required
    - _Requirements: 10.1, 10.2, 10.6_
  - [x] 12.2 Apply-to-lab consumes once, revokes on baseline drift, commits to the lab repo, dispatches `lab.apply_patch`; failure rolls back; resolution after apply + LayerTrace recovery gate
    - _Requirements: 10.3, 10.5, 4.6_
- [x] 13. Fault Lab experiments adapted from LayerTrace's scenario executor: per-scenario TTL, one live experiment per target, watchdog, `restore_failed` (`48a0d07`)
  - _Requirements: 13.2, 13.3, 13.4_
- [x] 13.1 Lab operations on labelled containers: GT-F001 inject / manual restore / TTL-expiry restore, GT-F004 in 3 cycles (export executed 0 times, sentinel empty; sentinel mount fixed in `44f4681`), apply-to-lab — real and attested (RL-07)
  - _Requirements: 13.1, 13.3, 10.5, 11.4_
- [x] 13.2 GT-F002 and GT-F003 ≥3 each on the lab host — PASS 3/3 each on 2026-11-12 (RL-07; lab-reliability spec, `docs/evidence/lab-2026-11-12/`)
- [ ] 13.3 GT-F006 (tool loop) with the real model — NOT_RUN (Fault Lab refuses `requires_real_model`; not wired)
  - _Requirements: 13.4, 11.6_

## M13 — Web console, overview API, CLI

- [x] 14. Console and CLI (`2257069`; backend 241, frontend 14)
  - [x] 14.1 React + TypeScript console on generated OpenAPI types, all PRD FR-10 pages, loading / empty / error states, two-step confirmation, `SIMULATED` badges
    - _Requirements: 15.1, 15.2, 15.3_
  - [x] 14.2 `GET /overview` and cross-incident lists; `ghosttrace` CLI (lab commands print NOT_RUN, exit 2); `scripts/dev_preview.py`; ledger `--scope core`
    - _Requirements: 17.2, 17.4_

## M14 — Deploy files, retention, scans, docs

- [x] 15. Delivery (`4cb6355`; backend 250, frontend 14)
  - [x] 15.1 Control-plane Dockerfile / compose (API on 127.0.0.1, no Docker socket), lab-host base image, lab compose with `ghosttrace.lab=true`, runner systemd unit, sandbox escape suite + dry run — authored only
  - [x] 15.2 LayerTrace `retention.py` adapted with its upstream test; ADR-0011
    - _Requirements: 16.3_
  - [x] 15.3 Dependency upgrades from `pip-audit` / `pnpm audit` findings; secret scan 0 findings; CI `dependency-audit` job
    - _Requirements: 17.5_
  - [x] 15.4 README (EN / 中文), architecture, limitations, API docs, runbooks, ledger, remote-lab pending list, delivery report
    - _Requirements: 17.3_
- [x] 15.5 Build and start control plane and lab stack images — PASS (RL-02; agent import crash fixed in `20fd6f1`)
- [x] 15.6 Sandbox escape tests on the production sandbox flags — PASS on rootless Docker, 11 tests + hard timeout (RL-08)
- [x] 15.7 Pin base images by digest — PASS (RL-09, `a19911b`; `--ulimit nproc` fallback for hosts without the pids cgroup)
- [x] 15.8 Rootless Docker for the runner, read-only root compatibility, systemd hardening vs rootless socket — PASS (RL-01, RL-10, RL-11; `ProtectHome=read-only`, `d394a6b`)

## M14+ — Probe, task interruption, identity, OCSF

- [x] 16. Lab-host probe integration (`e0ceaa4`, `41a4efb`, `b8b3095`; backend 289, frontend 15, upstream tests 143)
  - [x] 16.1 Vendor `inventory/unresolved.py` and `probe_service.py` (verbatim, then adapted); adapt `api/probes.py`; identity authority switch (ADR-0012)
    - _Requirements: 3.3_
  - [x] 16.2 Wire LayerTrace `task_interruption` after projection; reprocess late-resolved events
    - _Requirements: 3.5_
  - [x] 16.3 Unresolved-identity API and console card (operator, idempotent, audited)
    - _Requirements: 3.4_
  - [x] 16.4 OCSF 1.3.0 export through AI Aegis `siem_ocsf`
    - _Requirements: 11.7_
- [ ] 16.5 Probe against a real Docker daemon — NOT_RUN (RL-12)

## Console redesign

- [x] 17. "Lab Report" design system, bilingual EN / 中文 (`91f56bb`, `7fddf93`; frontend 23; browser check at 1440 and 375 px)
  - _Requirements: 15.4, 15.5_
- [x] 17.1 Playwright layout tests at 1280×800 / 1440×900 / 1920×1080 / mobile (PRD NFR-09) — spec `playwright-console-acceptance`: 103 Chromium tests in CI (four viewports); live judge read-only run 4/4 on the public site 2026-11-26 (`docs/evidence/browser-2026-11-26/`)
- [ ] 17.2 Audit login and report export (PRD FR-11) — not implemented
  - _Requirements: 16.1_

## Review fixes

- [x] 18. Sandbox mount policy: normalised deny list + allow-listed roots; remote CI PASS on run 42493717252 (`2e144bf`, `4b3898c`; 309 tests)
  - _Requirements: 12.5_
- [x] 19. P0 — verification verdict fails closed on missing evidence; reproduction requires exact runs and environment proof; remote CI PASS on run 42496716297 (`56c5615`; 318 tests)
  - _Requirements: 9.2, 9.3, 7.3_
- [x] 20. P1 — sessions bound to one credential id; duplicate actor ids and reused secrets refused; remote CI PASS on run 42497436888 (`a73e974`; 336 tests)
  - _Requirements: 14.2_
- [x] 21. Review batch (`2a65ff2`; 392 tests recorded locally, remote CI result not recorded)
  - [x] 21.1 P0 — per-job PostgreSQL on a capped non-root tmpfs, TCP `pg_isready` gate before seeding
    - _Requirements: 12.6_
  - [x] 21.2 P1 — exit codes checked for every docker / git step, partial stacks removed, API readiness gate, unique network names
    - _Requirements: 12.6_
  - [x] 21.3 P1 — POST replays carry the exact JSON body from the fault scenario or are refused
    - _Requirements: 7.2_
  - [x] 21.4 P1 — whole-segment diff allowlist; P1 — signatures match route and top frame file; patched replays failing differently are FAILED
    - _Requirements: 8.3, 7.4, 9.2_
  - [x] 21.5 P2 — job workdirs, worktrees, bundles and per-patch images cleaned; body limit on received bytes
    - _Requirements: 12.7, 14.4_
- [x] 22. P1-02 — one source-scope policy (`security/source_scope.py`) for diagnosis, RCA, hypothesis validation, patch context, diff policy and target registration (`ec39b8a`; `tests/unit/test_source_scope.py`; remote CI PASS on run 42507934283 for `35b2d28`)
  - _Requirements: 8.3, 8.4, 1.2_
- [x] 23. P1-01 — patch rejection revokes active approvals in the same transaction; apply-to-lab locks the patch and requires `approved_for_lab`; rejection after dispatch refused (`35b2d28`; 3 new integration tests in `tests/integration/test_approval_and_lab.py`; ruff and mypy clean)
  - _Requirements: 10.3, 10.4_
- [x] 23.1 Run the P1-01 integration tests — remote CI PASS on run 42507934283 (420 passed, Linux); on Windows they pass only after task 24.1
- [x] 24. P1-03 — apply-to-lab as a recoverable saga with an outbox job (ADR-0013; Kiro session; committed in `115f810`)
  - [x] 24.1 `LabRepo`: byte-exact stdin to `git apply`, `core.autocrlf=false`, commit trailers, inspection helpers
  - [x] 24.2 `lab_applies` table (migration `0002`); request transaction records intent + first worker step only
  - [x] 24.3 Worker steps commit / dispatch / rollback under a row lock, each inspecting the lab HEAD first (adopt own commit, abort on drift, `needs_attention` otherwise); runner result hook database-only
  - [x] 24.4 Reconciliation sweep with a per-step attempt limit; `GET /lab-applies/{id}` consistency check; `POST /lab-applies/{id}/reconcile`
  - [x] 24.5 `tests/integration/test_lab_apply_saga.py` (9 tests: failed request, happy path, crash after commit, crash after dispatch, interrupted `git apply`, foreign change, drift, moved history, rollback crash, reconcile limit)
    - _Requirements: 10.7, 10.8, 10.9, 10.10_
  - [x] 24.6 OTLP timestamps floored to microseconds exactly (float rounding could put a span 1 µs after a same-tick native event; seen on a host with a 0.3 ms clock)
    - _Requirements: 2.6_
- [x] 24.7 Remote CI run for P1-03…P1-05 — PASS on run 42551757089 (`115f810`)
- [x] 29. P1-04 — apply-to-lab acceptance in three stages with automatic baseline recovery (ADR-0014; Kiro session)
  - [x] 29.1 Protocol: `LabAcceptanceSpec` (tests and failing request of the approved verification, health timeout, stability window) and `LabAcceptanceReport` / `StageReport` / `RecoveryReport`
  - [x] 29.2 Docker executor: `deployed` (image built from the commit is the one running), `health_verified` (Docker health or stable running; `GET /health` 200 in the lab network), `business_recovered` (verification test, frozen regression, replays); stop at the first failure, upload `lab_acceptance` evidence, redeploy the baseline and re-check health
  - [x] 29.3 Saga: `dispatched → deployed → health_verified → business_recovered`; only the last marks `applied_to_lab`; failures keep stage evidence and recovery in `lab_applies.acceptance` and roll back; `service_not_recovered` audited; migration `0003`
  - [x] 29.4 Tests: `tests/unit/test_docker_lab_acceptance.py` (7), `tests/integration/test_lab_apply_saga.py` (+6), `test_approval_and_lab.py` adjusted
    - _Requirements: 10.5, 10.11_
- [x] 29.5 Staged acceptance on the real lab stack, success path: `deployed → health_verified → business_recovered`, attested, incident `resolved` (RL-13; recovery-gate race fixed in `a1a4cd7`)
- [x] 29.6 Failure path on the real lab stack: a patch that breaks `/health` stops at `health_verified`, baseline redeployed, saga `rolled_back` — PASS 2026-11-12 (RL-13, owner-approved drill; `docs/evidence/lab-2026-11-12/drill-1.json`)
- [x] 30. P1-05 — provisioned runner identity and signed evidence manifests (ADR-0015; Kiro session)
  - [x] 30.1 `POST /api/v1/runners` (admin) with executor kind, capabilities, target ids and pinned Ed25519 node key; docker runners cannot self-register; simulated self-registration off by default
  - [x] 30.2 Challenge enrollment (`/runners/enroll-challenge`, single-use nonce signed by the node key); `ghosttrace-runner --print-public-key`
  - [x] 30.3 `runner/attestation.py`: manifest bound to runner, job, lease, payload, result and artifact digests and host facts; verified on `complete` (`422 attestation_invalid` + audit otherwise); stored as `jobs.attestation`
  - [x] 30.4 Verification `verified`, reproduction workflow advance and apply acceptance require an attested job; lab experiments record `attested`
  - [x] 30.5 Tests: `tests/unit/test_runner_attestation.py` (16), `tests/integration/test_runner_identity.py` (6)
    - _Requirements: 12.8, 12.9, 12.10_
- [x] 30.6 Provisioned runner enrollment on the lab host — PASS (RL-14; wrong-key refusal tested in the integration suite only)

## Lab host and real model (Kiro sessions, 2026-11-09)

- [x] 31. First real deployment on an AWS EC2 lab host (control plane rootful, lab and sandboxes rootless on the same VM; deviation from ADR-0007 recorded); RK3588 board examined and rejected (no eBPF, TUN, raw table, pids cgroup) (`a19911b`, `20fd6f1`, `d394a6b`; remote CI PASS on run 42588922436 for `ad555b9`)
- [x] 32. Fixes found with the real model: agent spool off the read-only root (`41fa34d`), MCP Host header under DNS-rebinding protection (`f017e09`), out-of-order OTLP `last_seen` (`8f0b508`), GT-F004 sentinel volume on order-mcp (`44f4681`); remote CI PASS on run 42594992558 (`bd31faa`)
  - _Requirements: 2.6, 11.2_
- [x] 33. Fault Lab inject / restore as a recoverable saga (ADR-0016, migration `0004`, `6cf6346`; `tests/integration/test_lab_experiment_saga.py` 9 tests; remote CI PASS on run 42630653203); normal path real on the lab host for GT-F001 and GT-F004
  - _Requirements: 13.5, 13.6, 13.7_

## Open follow-ups

- [x] 28. Convert Fault Lab inject / restore to the saga pattern — done in task 33
- [x] 25. Record the remote CI result for `35b2d28` (run 42507934283, 420 passed) in `docs/plan/development-progress.md`
  - _Requirements: 17.3_
- [x] 26. Correct `docs/limitations.md` (probe and L9 wired since `b8b3095`; lab-host results synchronised with `remote-lab-pending.md` on 2026-11-09)
  - _Requirements: 17.3_
- [ ] 27. Rules-owner decisions: reuse-ratio scope, ledger additions, ADR-0011 / ADR-0012 / ADR-0013 / ADR-0016, the single-VM lab deviation from ADR-0007
  - [x] 27.1 Reuse ratio — decided 2026-11-26 by the owner: whole tree 57.6 %, core 65.1 % at `3eb5e73` accepted for the release as measured, no code changed to move them (ADR-0018; history: 60.1 % / 68.0 % at `2aa2a83`)
  - [ ] 27.2 Ledger additions, ADR-0011 / 0012 / 0013 / 0016, the single-VM deviation from ADR-0007 — still open
  - _Requirements: 17.2_
- [x] 34. Re-run RL-15 end to end: LLM diagnosis → LLM patch → real verification → human approval → apply `business_recovered` — PASS 2026-11-25 (task 7.4): GT-F001 strict runs 8–11 and `ai-smoke-1`, GT-F002 run 4 and `mcp-smoke-1` STRICT_PASS; evidence `docs/evidence/lab-2026-11-23/`, `lab-2026-11-24/`, `lab-2026-11-25/`
- [ ] 35. Remaining lab-host items: AI Aegis sidecar container (RL-05), container probe on a real daemon (RL-12); LayerTrace live adapter (RL-04) PASS 2026-11-26
- [ ] 36. Final delivery v1.0.0 (PRD §18.2): evidence archive, documents, tool record, Devpost, release notes, judge guide, publication checks; merge, tag, Release and making the repository public only on the owner's confirmation — spec `final-delivery`
