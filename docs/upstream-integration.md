# Upstream integration ledger

Project rules §5.3 require this ledger. Status values: `vendored-tested`
(upstream code copied, executed and covered by tests in GhostTrace),
`dependency-tested` (AI Aegis package called and covered by tests),
`adapted-tested`, `planned`, `blocked`. A capability is only described as
integrated in public material when its status ends in `-tested` **and** the
test exercises real upstream code.

Upstream commits: LayerTrace `2c500731c4011d1a0d510856ae82956e54cec531`;
AI Aegis `ai-aegis==1.0.3` (= `f95d5b86afdd4be1ecfad9ad57442439eb815098`).

## LayerTrace (rules §3.1)

| ID | Upstream | Mode | GhostTrace location | Tests | Status |
|---|---|---|---|---|---|
| L1 | `diagnosis/association.py` | vendored | `_vendor/layertrace/apps/control_plane/diagnosis/association.py` | `tests/upstream/layertrace/unit/diagnosis/test_object_scope.py` | vendored-tested |
| L2 | `diagnosis/rule_loader.py` + `diagnostic-rule.schema.json` | vendored | `_vendor/.../diagnosis/rule_loader.py`, `_vendor/layertrace/specs/...` | upstream R0–R4 tests | vendored-tested |
| L3 | `integrations/protocols.py` | vendored | `_vendor/.../integrations/protocols.py` | upstream tests | vendored-tested |
| L4 | `evaluators/r0..r4` + `rules/R0..R4` | vendored | `_vendor/.../diagnosis/evaluators/`, `_vendor/layertrace/rules/` | `test_r0_process_exit.py`, `test_r1_oom.py`, `test_r2_*`, `test_r2_r3_r4.py` | vendored-tested |
| L5 | `diagnosis/service.py` | vendored (runs on GhostTrace models via shim) | `_vendor/.../diagnosis/service.py`, driven by `diagnosis/engine.py` | `tests/integration/test_diagnosis.py` | vendored-tested |
| L6 | `diagnosis/context.py` | vendored | `_vendor/.../diagnosis/context.py` | `test_baseline_episode.py`, `test_diagnosis.py` | vendored-tested |
| L7 | `diagnosis/evidence.py` | vendored | `_vendor/.../diagnosis/evidence.py` (summary allow-list extended at runtime) | `test_diagnosis.py` | vendored-tested |
| L8 | `diagnosis/baseline.py` | vendored | `_vendor/.../diagnosis/baseline.py` | R2/R4 tests use `_percentile` | partially tested |
| L9 | `diagnosis/task_interruption.py` | vendored | `_vendor/.../diagnosis/task_interruption.py` | — | vendored, **not wired**: it infers interruptions from container-exit facts, which only the lab-host Docker probe (L15) produces; GhostTrace currently gets task outcomes from task events/spans |
| L10 | `inventory/identity.py`, `temporal_graph.py`, `relationships.py`, `service.py` | vendored | `_vendor/.../inventory/` (used by `ingestion/service.py`, `build_context`) | `test_ingestion_pipeline.py`, `test_diagnosis.py` | vendored-tested (`service.py`, `temporal_graph.py`) |
| L11 | `ingestion/redaction.py` | vendored | `_vendor/.../ingestion/redaction.py` | `test_identity_redaction.py` | vendored-tested |
| L12 | `ingestion/repository.py` | vendored | `_vendor/.../ingestion/repository.py` | `test_ingestion_pipeline.py` | vendored-tested |
| L13 | `incidents/service.py`, `recovery.py`, `event_alerts.py` | vendored | `_vendor/.../incidents/`, driven by `incidents/detection.py` | `test_fingerprint_state.py`, `test_incident_detection.py` | vendored-tested |
| L14 | `tasks/projection.py` | vendored | `_vendor/.../tasks/projection.py` | `test_ingestion_pipeline.py` | vendored-tested |
| L15 | `agents/vm_probe/*` | vendored | `_vendor/layertrace/agents/vm_probe/`; `spool.py` (`BoundedSpool`, `backoff_delay`) is used by `sdk/events.py` | spool: target/SDK tests (`test_incident_detection.py`, target tests); Docker discovery/proxy: — | spool vendored-tested; Docker probe NOT_RUN (needs a Docker host, RL-02) |
| L16 | `scenarios/real_lab.py` (+ `scenarios/executor.py` TTL/restore semantics) | adapted | `runner/executors/docker.py` (label gate, full container IDs, bounded duration, restore verification), `lab/experiments.py` (TTL, watchdog, `restore_failed`) | builders: `tests/unit/test_verification_verdict.py`, `tests/unit/test_sandbox_harness.py`; experiments: `test_approval_and_lab.py::test_fault_lab_experiments` (simulated runner) | adapted; Docker execution NOT_RUN (RL-06/RL-07) |
| L17 | `api/errors.py`, `api/pagination.py`, `auth.py` | vendored (ApiError, cursors) / adapted (auth, sessions) | `api/errors.py`, `api/deps.py`, `api/auth.py` | `test_incident_detection.py::test_auth_on_ingestion` | adapted-tested |
| L18 | `worker.py` (periodic job loop), `retention.py` | adapted | `worker/main.py`, `worker/sweeps.py`, `worker/retention.py` (ADR-0011) | `tests/integration/test_retention.py` (ported upstream test + repair-trail case); worker drain in `test_diagnosis.py`, `test_repro_and_patch.py` | adapted-tested |
| L19* | `packages/contracts/schemas.py` | vendored | event contract for `/events:batch`, OTLP mapping, LayerTrace adapter validation | `test_ingestion_pipeline.py`, `tests/contracts/test_layertrace_adapter.py` | vendored-tested |
| L20* | `workloads/demo_agent/events.py` | vendored | `ghosttrace/sdk/events.py`, `sdk/identity.py` (used by the support target) | target tests, `test_incident_detection.py` (`/events:batch` ACK contract) | vendored-tested |

`*` proposed additions from the implementation plan §10 (awaiting the rules owner).

## AI Aegis (rules §3.2)

| ID | Upstream module | Mode | GhostTrace location | Tests | Status |
|---|---|---|---|---|---|
| A1 | `aegis.app.services.pretool_pipeline` | dependency | `security/aegis.py` | `tests/unit/test_aegis_provider.py`, target `test_agent_flow.py`, `test_gt_f004_injection.py` | dependency-tested |
| A2 | `aegis.app.services.immune_learning` | dependency | `incidents/loops.py` (R13), `security/aegis.py` | `test_incident_detection.py::test_tool_loop_detected…` | dependency-tested |
| A3 | `aegis.core.tool_permissions.engine` | dependency | `security/aegis.py`, `security/policy.py`, `policies/tools.yaml` | `test_aegis_provider.py` | dependency-tested |
| A4 | `aegis.guardian.runtime` | dependency | `security/aegis.py` (AegisDetectors) | `test_gt_f004_injection.py`, `test_security_api.py` | dependency-tested |
| A5 | `aegis.core.modes.local.local_analyzer` + community rules | dependency | `security/aegis.py` | `test_aegis_provider.py`, `test_gt_f004_injection.py` | dependency-tested |
| A6 | `sdks/aegis-sdk-langgraph/_core.py` (vendored byte-identical) + Aegis `runtime_pipeline` route | vendored + route served by `security/aegis_engine.py` | `security/sidecar.py` | `tests/integration/test_aegis_sidecar.py` (real uvicorn HTTP) | vendored-tested |
| A7 | `custom_tools._compute_audit_row_hash`, chain verify | adapted | `audit/chain.py` | `test_incident_detection.py::test_workflow_transition_cas_and_audit_chain` | adapted-tested |
| A8 | `jit_access` grants | adapted | `approval/service.py` (bounded single-use approvals bound to digest/version/target/baseline; status transitions only, never deleted) | `tests/integration/test_approval_and_lab.py` | adapted-tested |
| A9 | `skill_scanner.SkillScannerService` | dependency | `repair/risk.py` (scans the patched worktree; introduced findings ≥ high block the patch) | `tests/integration/test_repro_and_patch.py` (clean patch, shell/code-exec patch blocked) | dependency-tested |
| A10 | `aegis.utils.security` | dependency | `ingestion/redact.py` (mask_sensitive_value), `diagnosis/engine.py` and `repair/` (secure_path_join, path validation) | `test_redaction.py`, `test_diagnosis.py`, `test_diff_policy.py`, `test_repro_and_patch.py` | dependency-tested |
| A11 | `aegis.app.services.siem_ocsf` (OCSF 1.3.0 export) | dependency (P1) | — | — | not integrated (P1, out of the delivered scope; no OCSF export endpoint exists) |

## Reuse ratio

Run `python scripts/reuse_ledger.py` (whole `src/ghosttrace`) and
`python scripts/reuse_ledger.py --scope core` (the module list in rules §2.3:
ingestion, correlation, diagnosis, reproduction, repair, verification, policy,
audit, lab, jobs — i.e. without `api/`, `cli.py`, `config.py`). No file is
reclassified to move either number; both are recorded.

| Milestone | Whole tree | Core scope (§2.3) | Note |
|---|---|---|---|
| M3 | 71.8 % | — | before the API surface grew |
| M13 | 61.0 % | 71.1 % | the HTTP API layer (≈2.1 k original lines, routers/serialisation for the console) is outside the §2.3 enumeration and pulls the whole-tree share below the 65–75 % band. The rules' primary measure is the capability list (§3 vs §4); which code-line scope applies is for the rules owner to confirm. |

Per-milestone notes are in `docs/plan/development-progress.md`.

## Known upstream issues found during integration

| Upstream | Issue | GhostTrace handling |
|---|---|---|
| AI Aegis 1.0.3 | `aegis-sdk-langgraph` `_core.AegisClient.evaluate` sends `base_decision` in `allow/confirm/block`, while `/api/runtime/pretool/decide` accepts only `allow/ask/deny` (HTTP 422). The SDK maps the 422 to "unreachable", so any non-allow base decision fails closed in enforce mode. Found by `tests/integration/test_aegis_sidecar.py`. | `security/sidecar.py` sends the route vocabulary (`ask`/`deny`); vendored SDK left unmodified. |
| AI Aegis 1.0.3 | Guardian ML flags some benign short texts (e.g. "Gift wrap requested, thank you!") as prompt injection. | Detectors only inform decisions; read-only tools are never denied on detector output alone (fusion rule applies to sensitive tools). Documented in `docs/limitations.md`. |
| AI Aegis 1.0.3 | `aegis.utils.security.is_api_key_format` treats any 20+ char `[A-Za-z0-9_-]` token as a key (masks tool names, ids). | GhostTrace uses Aegis' key-name masking (`mask_sensitive_value`) and pattern scrubbing for values instead of the value heuristic. |
