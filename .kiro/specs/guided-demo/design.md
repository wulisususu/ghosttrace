# Design — Guided Demo

## Data (existing endpoints only)

| step | source | picked object |
|---|---|---|
| inject | `GET /lab/experiments` | newest experiment with `target_id == incident.target_id` and `created_at <= incident.first_seen` |
| detect | `GET /incidents/{id}` | the incident |
| diagnose | `GET /incidents/{id}/diagnoses` | highest revision |
| reproduce | `GET /incidents/{id}/reproductions` | newest |
| patch | `GET /incidents/{id}/patches` | newest that is not `superseded` (else newest) |
| verify | `GET /patches/{id}/verifications` | newest |
| approval | `GET /patches/{id}/approvals` | newest |
| apply | `GET /patches/{id}/lab-applies` | newest |

## Derivation (`src/lib/guide.ts`)

`deriveSteps(input) -> GuideStep[]` is pure. Each step:
`{ id, state, facts: [label, value][], refs: {label, to}[], note?, action: {to, key} }`.
`nextStep(steps)` is the first step whose state is not terminal-good
(`real`, `verified`, `done`).

State rules (the API value → guide state):

- inject: no experiment → `not_started`; status in requested…restoring (live) →
  `in_progress` until `running`/`restored` where it is `real` or `simulated` by
  `execution_mode`; `failed`/`restore_failed` → `failed`; `needs_attention` →
  `attention`; `cancelled` → `not_started`.
- detect: incident present → `done`.
- diagnose: none → `not_started`; `supported` → `done`; `partial` /
  `insufficient_evidence` → `attention`; `contradicted` → `failed`. Fact
  "produced by" from `generated_by` and `llm.agreement`.
- reproduce: none → `not_started`; `queued`/`running` → `in_progress`;
  `completed` + `reproduced` → `real` | `simulated` by `execution_mode`;
  `flaky` / `inconclusive` / `not_reproduced` → `attention`; `failed` /
  `blocked` → `failed`.
- patch: none → `not_started`; `failed` (policy violations) / `rejected` →
  `failed`; otherwise `done`, with "written by" LLM or human from
  `model_provenance.generated_by`.
- verify: none → `not_started`; `queued`/`running` → `in_progress`;
  `verified` → `verified`; `PASSED` + `simulated` → `simulated`; `PASSED` but
  not verified (real, unattested) → `attention`; anything else → `failed`.
- approval: none → `waiting`; `active` / `consumed` → `done`; `rejected` /
  `revoked` → `failed`; `expired` / `cancelled` → `waiting`.
- apply: none → `waiting` if approved else `not_started`; requested…health_verified
  → `in_progress`; `business_recovered` → `real`; `simulated` → `simulated`;
  `rollback_pending` / `rolled_back` / `aborted` → `failed`; `needs_attention`
  → `attention`. Fact: incident `resolved`.

## UI (`src/pages/Guide.tsx`)

- Header with the state legend (badges in the existing "Lab Report" style).
- Incident picker (`Select`), default newest open incident.
- Ordered list of eight step cards: number, title, one-line "what this proves",
  state badge, facts, refs, and for the next step an ink box "Next: … → open".
- Footer note: read-only; approvals happen on the patch page by a human.
- Route `/guide` and `/guide/:incidentId`; nav entry "Guide" (phone: in "More");
  overview links to it.
- `IncidentDetailPage` reads `?tab=`.
