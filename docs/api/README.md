# GhostTrace API

All endpoints are under `/api/v1/` (plus `/health/*`). The machine-readable
contract is [`openapi.json`](openapi.json) (regenerate with
`make openapi`; a test fails when it drifts from the code). A running server
also serves it at `/openapi.json` and an explorer at `/docs`.

## Conventions

- **Authentication.** `Authorization: Bearer <token>` with a token from
  `GHOSTTRACE_TOKENS`, or a console session (`POST /api/v1/session` exchanges a
  token for an HttpOnly cookie; state-changing requests from a session must
  send the `X-CSRF-Token` header that matches the `ghosttrace_csrf` cookie).
  Runners use their own scoped credential.
- **Roles.** `viewer` (read), `operator` (diagnose, reproduce, verify, Fault
  Lab), `approver` (approve/reject, apply to lab), `admin`, `ingest`
  (telemetry and security decisions from the target only).
- **Idempotency.** Key write endpoints require `Idempotency-Key`; replaying the
  same key with the same body returns the original result, a different body
  returns `409 idempotency_key_reused`.
- **Long-running work** returns `202 Accepted` with a real `job_id`; poll
  `GET /api/v1/jobs/{job_id}`.
- **Optimistic concurrency.** Incident transitions carry `expected_version`
  (`409 version_conflict` when stale).
- **Errors.** `{"error": {"code", "message", "details"?}, "request_id"}`
  (LayerTrace error contract); every response carries `X-Request-Id`.
- **Pagination.** Bounded `limit` (max 200) and cursors where lists can grow.
- **Provenance.** Facts carry `source_type` (`live_execution`,
  `recorded_response_replay`, `synthetic_fixture`, `manual_annotation`,
  `llm_inference`); runner results carry `execution_mode` (`real` or
  `simulated`). `verified` is true only for real runs that passed
  before-fail/after-pass/regression.

## Endpoints by area

| Area | Endpoints |
|---|---|
| Health | `GET /health/live`, `GET /health/ready` |
| Session | `POST /api/v1/session`, `GET /api/v1/session/me`, `DELETE /api/v1/session` |
| Telemetry (role `ingest`) | `POST /api/v1/otlp/v1/traces` (OTLP/HTTP protobuf or JSON), `POST /api/v1/events:batch` (LayerTrace event contract), `POST /api/v1/telemetry/events` |
| Targets, sources, integrations | `GET/POST /api/v1/targets`, `GET /api/v1/targets/{id}/sources`, `GET /api/v1/targets/{id}/integrations`, `GET /api/v1/sources`, `GET /api/v1/integrations`, `POST /api/v1/integrations/layertrace/sync` |
| Tasks and traces | `GET /api/v1/tasks`, `GET /api/v1/tasks/{task_id}/trace`, `GET /api/v1/traces/{trace_id}` |
| Incidents | `GET /api/v1/incidents`, `GET /api/v1/incidents/{id}`, `…/timeline`, `…/evidence`, `POST …/acknowledge`, `POST …/severity`, `POST …/transitions` |
| Diagnosis | `POST /api/v1/incidents/{id}/diagnoses` (202), `GET /api/v1/incidents/{id}/diagnoses`, `GET /api/v1/diagnoses/{id}` |
| Reproduction | `POST /api/v1/incidents/{id}/reproductions` (202), `GET /api/v1/incidents/{id}/reproductions`, `GET /api/v1/reproductions`, `GET /api/v1/reproductions/{id}`, `GET /api/v1/fault-samples` |
| Patches | `POST /api/v1/diagnoses/{id}/patches` (LLM, 202), `POST /api/v1/diagnoses/{id}/patches/manual`, `GET /api/v1/incidents/{id}/patches`, `GET /api/v1/patches`, `GET /api/v1/patches/{id}`, `POST /api/v1/patches/{id}/reject` |
| Verification | `POST /api/v1/patches/{id}/verifications` (202), `GET /api/v1/patches/{id}/verifications`, `GET /api/v1/verifications`, `GET /api/v1/verifications/{id}` |
| Approval and apply | `POST /api/v1/patches/{id}/approvals`, `GET /api/v1/patches/{id}/approvals`, `POST /api/v1/approvals/{id}/cancel`, `POST /api/v1/patches/{id}/apply-to-lab` (202; returns the saga's first worker step as `job_id` and `apply_id`, ADR-0013), `GET /api/v1/patches/{id}/lab-applies`, `GET /api/v1/lab-applies/{id}` (with live lab HEAD consistency and the per-stage `acceptance` evidence: `deployed → health_verified → business_recovered`, ADR-0014; only `business_recovered` means `applied_to_lab`), `POST /api/v1/lab-applies/{id}/reconcile` (approver; only from `needs_attention`) |
| Fault Lab (`LAB_ENABLED=true`) | `GET /api/v1/lab/scenarios`, `GET/POST /api/v1/lab/experiments`, `GET /api/v1/lab/experiments/{id}`, `POST /api/v1/lab/experiments/{id}/restore` |
| Security (AI Aegis) | `POST /api/v1/security/decide` (role `ingest`), `POST /api/v1/security/scan`, `GET /api/v1/security/events`, `GET /api/v1/security/events/export?format=ocsf&redaction=minimal\|standard` (OCSF 1.3.0 class 1007 via the Aegis encoder) |
| Identities (LayerTrace T066) | `GET /api/v1/identities/unresolved` (suggestions are hints only), `POST /api/v1/identities:reassociate` (operator, `Idempotency-Key`, audited) |
| Lab-host probe (probe credential; ADR-0012) | `POST /api/v1/probes:register` (registration secret; only with `GHOSTTRACE_IDENTITY_AUTHORITY=probe`), `POST /api/v1/probes/{id}:heartbeat`, `POST /api/v1/probes/{id}:inventory`, `POST /api/v1/probes/{id}/events` (LayerTrace event contract), `POST /api/v1/probes/{id}:revoke` (admin) |
| Jobs | `GET /api/v1/jobs`, `GET /api/v1/jobs/{id}`, `POST /api/v1/jobs/{id}/cancel` |
| Runners (admin) | `POST /api/v1/runners` (provision: executor kind, capabilities, target ids, pinned Ed25519 node key; ADR-0015), `GET /api/v1/runners`, `POST /api/v1/runners/{id}/revoke` |
| Runner enrollment (registration secret) | `POST /api/v1/runners/enroll-challenge` (single-use nonce for a provisioned runner), `POST /api/v1/runners/register` (provisioned runners sign the nonce; only simulated runners may self-register, and only with `RUNNER_ALLOW_SIMULATED_SELF_REGISTRATION=true`) |
| Runner protocol (runner credential) | `POST /api/v1/runner/heartbeat`, `POST /api/v1/runner/jobs/claim`, `POST /api/v1/runner/jobs/{id}/heartbeat`, `…/artifacts`, `…/complete` (a `real` result needs a signed `attestation` manifest that verifies against the job, lease, result and uploaded artifacts, else `422 attestation_invalid`), `…/fail`, `…/cancelled`, `GET /api/v1/runner/lab-repo/bundle` |
| Audit and settings | `GET /api/v1/audit`, `GET /api/v1/audit/integrity`, `GET /api/v1/settings` |
| Console overview | `GET /api/v1/overview` |

## Example: GT-F001 from diagnosis to approval

```bash
T="Authorization: Bearer $GHOSTTRACE_TOKEN"
curl -s -H "$T" "http://127.0.0.1:8080/api/v1/incidents?limit=5"
curl -s -X POST -H "$T" -H "Idempotency-Key: diag-$(uuidgen)" -H 'Content-Type: application/json' \
     -d '{"use_llm": false}' "http://127.0.0.1:8080/api/v1/incidents/$INCIDENT/diagnoses"   # → 202 {job_id}
curl -s -H "$T" "http://127.0.0.1:8080/api/v1/jobs/$JOB"
curl -s -H "$T" "http://127.0.0.1:8080/api/v1/incidents/$INCIDENT/diagnoses"
curl -s -X POST -H "$T" -H "Idempotency-Key: repro-$(uuidgen)" -H 'Content-Type: application/json' \
     -d '{"runs": 3}' "http://127.0.0.1:8080/api/v1/incidents/$INCIDENT/reproductions"     # needs an online runner
```

Approval (`POST /api/v1/patches/{id}/approvals`) is refused unless the latest
verification is `verified=true` (a real sandbox run) and the caller is an
`approver` who did not author the patch.
