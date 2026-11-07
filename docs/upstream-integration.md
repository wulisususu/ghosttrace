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
| L5 | `diagnosis/service.py` | vendored (runs on GhostTrace models via shim) | `_vendor/.../diagnosis/service.py` | — | planned (M6) |
| L6 | `diagnosis/context.py` | vendored | `_vendor/.../diagnosis/context.py` | `test_baseline_episode.py` | vendored-tested (episode); DB path planned (M6) |
| L7 | `diagnosis/evidence.py` | vendored | `_vendor/.../diagnosis/evidence.py` | — | planned (M6) |
| L8 | `diagnosis/baseline.py` | vendored | `_vendor/.../diagnosis/baseline.py` | R2/R4 tests use `_percentile` | partially tested |
| L9 | `diagnosis/task_interruption.py` | vendored | `_vendor/.../diagnosis/task_interruption.py` | — | planned (M5) |
| L10 | `inventory/identity.py`, `temporal_graph.py`, `relationships.py`, `service.py` | vendored | `_vendor/.../inventory/` | — | planned (M3) |
| L11 | `ingestion/redaction.py` | vendored | `_vendor/.../ingestion/redaction.py` | `test_identity_redaction.py` | vendored-tested |
| L12 | `ingestion/repository.py` | vendored | `_vendor/.../ingestion/repository.py` | — | planned (M2/M3) |
| L13 | `incidents/service.py`, `recovery.py`, `event_alerts.py` | vendored | `_vendor/.../incidents/` | `test_fingerprint_state.py` | vendored-tested (pure parts); DB path planned (M5) |
| L14 | `tasks/projection.py` | vendored | `_vendor/.../tasks/projection.py` | — | planned (M3) |
| L15 | `agents/vm_probe/*` | vendored | `_vendor/layertrace/agents/vm_probe/` | — | planned (M2/M11) |
| L16 | `scenarios/real_lab.py` | vendored (reference for runner executor) | `_vendor/layertrace/scenarios/real_lab.py` | — | planned (M8/M11) |
| L17 | `api/errors.py`, `api/pagination.py`, `auth.py` patterns | vendored / adapted | `_vendor/.../api/` | — | planned (M5) |
| L19* | `packages/contracts/schemas.py` | vendored | `_vendor/layertrace/packages/contracts/schemas.py` | — | planned (M2/M3) |
| L20* | `workloads/demo_agent/events.py`, `tracing.py` | vendored | `_vendor/layertrace/workloads/demo_agent/` | — | planned (M1) |

`*` proposed additions from the implementation plan §10 (awaiting the rules owner).

## AI Aegis (rules §3.2)

| ID | Upstream module | Mode | GhostTrace location | Tests | Status |
|---|---|---|---|---|---|
| A1 | `aegis.app.services.pretool_pipeline` | dependency | `security/aegis.py` | — | planned (M4) |
| A2 | `aegis.app.services.immune_learning` | dependency | `security/aegis.py`, R13 loop rule | — | planned (M4/M6) |
| A3 | `aegis.core.tool_permissions.engine` | dependency | `security/aegis.py`, `policies/tools.yaml` | — | planned (M4) |
| A4 | `aegis.guardian.runtime` | dependency | `security/aegis.py` | — | planned (M4) |
| A5 | `aegis.core.modes.local.local_analyzer` + community rules | dependency | `security/aegis.py` | — | planned (M4) |
| A6 | `sdks/aegis-sdk-langgraph` semantics | adapter | `security/sidecar.py` | — | planned (M4, remote lab) |
| A7 | `custom_tools._compute_audit_row_hash`, chain verify | adapted | `audit/chain.py` | — | planned (M5) |
| A8 | `jit_access` grants | adapted | `approval/service.py` | — | planned (M12) |
| A9 | `skill_scanner.SkillScannerService` | dependency | `repair/risk.py` | — | planned (M9) |
| A10 | `aegis.utils.security` | dependency | `repair/paths.py`, `ingestion/redact.py` | — | planned (M2/M9) |

## Reuse ratio

Run `python scripts/reuse_ledger.py`. Recorded values per milestone are in
`docs/plan/development-progress.md`.
