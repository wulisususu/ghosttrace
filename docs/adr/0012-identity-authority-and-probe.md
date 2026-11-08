# ADR-0012: Identity authority (telemetry or probe) and the lab-host probe API

- Status: accepted by the development agent; **awaiting confirmation by the rules owner** (rules §2.2.2, §10)
- Date: 2026-11-08

## Context

Rules §3.1 L15 require LayerTrace's container probe (`agents/vm_probe/*`) and
L10 its identity rules (full container ID + start time; same name is not the
same instance; unresolved identities stay visible). In LayerTrace the probe is
the only component that creates container and service-instance identities;
workloads read the identity the probe observed (`/identity/services.json`) and
their events stay `unresolved` until the probe inventory names them.

GhostTrace was developed without Docker, so its OTLP / event-batch ingestion
registers service instances itself (`IngestionService.register_identity`).
The vendored probe could not deliver anything: GhostTrace had no probe API, and
the vendored task-interruption inference (L9) therefore never received a
container-exit fact. Running both registration paths at once would make the
probe and telemetry fight over the same aliases (`bind_alias` closes the other
side's binding; an earlier `valid_from` violates `alias_validity`).

## Decision

1. A single setting, `GHOSTTRACE_IDENTITY_AUTHORITY`, chooses the owner:
   - `telemetry` (default; development and any deployment without a probe):
     unchanged behaviour, telemetry registers its own instances.
   - `probe` (lab host running the probe): LayerTrace semantics. OTLP and event
     batches never create instances; their events stay `unresolved` until the
     probe inventory resolves them (vendored `resolve_pending_events`), and
     GhostTrace then re-runs task projection, task-interruption inference and
     incident detection for exactly those events (LayerTrace T066 "recompute
     after identity completion").
2. The probe API is LayerTrace's `apps/control_plane/api/probes.py`, adapted
   (`src/ghosttrace/api/routers/probes.py`): same routes, credential hashing,
   expiry, installation binding, heartbeat accounting and vendored inventory
   service (`inventory/probe_service.py`, unchanged). Adaptations are data and
   auth layer only: GhostTrace settings/session/errors; registration opens only
   with `GHOSTTRACE_IDENTITY_AUTHORITY=probe` **and** `PROBE_REGISTRATION_SECRET`;
   the host is a `lab-host` VM resource (GhostTrace has no ZSvirt platform sync,
   so upstream's `zsvirt_enabled` branch is dropped); probe credentials are
   accepted on probe routes only (never by the general API principal); revoke
   requires the GhostTrace `admin` role; register and revoke are written to the
   audit chain.
3. The support target reads the probe's identity document when
   `SUPPORT_IDENTITY_FROM_PROBE=1` (vendored `wait_for_identity`,
   `require_current=True`), so OTLP spans and task events carry the probe's
   `container_id@StartedAt` instance ID; it refuses to start with an identity
   the probe has not observed for its own container.
4. Unresolved identities are listed (`GET /api/v1/identities/unresolved`,
   vendored `pending_identities`); suggestions are never applied. An operator
   confirms one (`POST /api/v1/identities:reassociate`, Idempotency-Key, audited;
   vendored `reassociate_unresolved`), restricted to the resource kind of the
   identity's namespace.

## Consequences

- L9 and L15 are wired end to end; `tests/integration/test_probe_ingestion.py`
  drives the vendored probe code (registration, discovery, Docker event mapping,
  SQLite outbox) against the real app and PostgreSQL. The real Docker daemon
  path stays NOT_RUN (RL-12).
- A deployment must pick one authority. Switching an existing database from
  `telemetry` to `probe` leaves the telemetry-created instances in place; the
  probe creates its own, and old telemetry stays attached to the old ones
  (documented in `docs/runbooks/remote-lab.md`).
- The vendored socket proxy forwards container inspect, which includes the
  lab containers' environment, to the probe process (it never uploads it).
  Lab secrets are lab-only by design (`docs/limitations.md`).
