# ADR-0001: Single `ghosttrace` Python namespace and repository layout

- Status: accepted (2026-11-07)
- Deviation from: PRD §4.3 suggested `apps/api`, `apps/worker`, `packages/*`

## Context
LayerTrace's top-level Python packages are named `apps`, `agents`, `packages`,
`integrations`, `workloads`. Vendoring them next to a GhostTrace `apps/` or
`packages/` package would collide on import.

## Decision
All GhostTrace Python code lives in one package, `src/ghosttrace/`
(`api/`, `worker/`, `runner/`, `ingestion/`, `correlation/`, `incidents/`,
`diagnosis/`, `rca/`, `reproduction/`, `repair/`, `verification/`,
`approval/`, `security/`, `audit/`, `jobs/`, `lab/`, `adapters/`, `domain/`).
Vendored LayerTrace code keeps its upstream tree under
`src/ghosttrace/_vendor/layertrace/`. The support target is a separate uv
workspace member (`examples/customer-support-agent`, package `support_target`).
The React console is `apps/web/`.

## Consequences
One import root, no collisions, upstream provenance obvious from the path.
