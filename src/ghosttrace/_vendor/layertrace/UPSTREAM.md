# Vendored LayerTrace code

- Upstream: https://github.com/chennaji9/LayerTrace (Apache-2.0)
- Commit: `2c500731c4011d1a0d510856ae82956e54cec531` (verified present in the official repository on 2026-11-07)
- Local research mirror: `LayerTrace/` (Forkerr mirror, read-only, not part of this repository)
- File list with original SHA-256: [`UPSTREAM_FILES.md`](UPSTREAM_FILES.md); full license text: [`LICENSE`](LICENSE)

## How the code entered GhostTrace

1. Commit `1f163e8` and `6fd1862`: byte-for-byte copies of the upstream files.
2. `scripts/vendor_layertrace.py`: mechanical changes only — import roots
   (`apps.` / `agents.` / `packages.` / `workloads.`) rewritten to
   `ghosttrace._vendor.layertrace.*`, SPDX/provenance header prepended, empty
   `__init__.py` files added.
3. Hand adaptations (listed below), each in its own commit.

## Behavioural / structural adaptations

| File | Change | Reason |
|---|---|---|
| `apps/control_plane/models/relationship.py` | ORM class removed; vocabulary (`RELATIONSHIP_TYPES`, `ALLOWED_RELATION_PAIRS`) kept; `Relationship` re-exported from `ghosttrace.db.models` | One mapping per table; GhostTrace uses portable column types |
| `tests/**` (moved to `tests/upstream/layertrace/`) | import paths only | run upstream tests against vendored code |

## GhostTrace shims inside this tree (not upstream code)

| File | Purpose |
|---|---|
| `apps/control_plane/config.py` | exposes `ghosttrace.config.get_settings` (same field names/defaults as LayerTrace) |
| `apps/control_plane/models/__init__.py` | re-exports GhostTrace ORM models under LayerTrace names |
| `apps/control_plane/models/base.py` | re-exports GhostTrace declarative base |

Each shim carries `Provenance: original (shim)` in its header.

## Executed upstream tests

`tests/upstream/layertrace/` — 119 tests ported from LayerTrace `tests/unit`
(diagnosis R0–R4, object scope, baseline episode, incident fingerprint/recovery,
identity redaction).  They run in GhostTrace CI against the vendored modules.
