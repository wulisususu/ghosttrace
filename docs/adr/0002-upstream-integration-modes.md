# ADR-0002: How LayerTrace and AI Aegis code enters GhostTrace

- Status: accepted (2026-11-07)

## Decision
- **LayerTrace → vendored source.** Files are copied byte-for-byte (commits
  `94c8659`, `8ab44dd`), then adapted mechanically by
  `scripts/vendor_layertrace.py` (import roots, headers) and by hand in
  separate commits. GhostTrace provides shims (`apps/control_plane/config.py`,
  `models/__init__.py`, `models/base.py`) so DB-bound LayerTrace services
  (diagnosis context/revision/evidence/baseline, temporal topology, inventory,
  ingestion repository, task projection, event alerting, recovery) execute
  against GhostTrace's own models, which keep LayerTrace column names.
  Reason: the upstream package names collide (ADR-0001) and the upstream
  models are coupled to ZSvirt tenancy.
- **AI Aegis → pinned dependency.** `ai-aegis==1.0.3` is imported and called
  in-process. Only SQLite-coupled pieces (audit hash chain, JIT grants) are
  adapted to PostgreSQL in GhostTrace modules with provenance headers.
- An optional HTTP `LayerTraceAdapter` reads a live LayerTrace instance; it is
  `connected` only after a real call succeeds (PRD §5.1).

## Consequences
Upstream algorithms run unmodified; 119 upstream LayerTrace tests run in CI.
GhostTrace must keep model column names compatible with the vendored code.
