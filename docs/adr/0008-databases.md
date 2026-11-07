# ADR-0008: Separate databases; real PostgreSQL in tests

- Status: accepted (2026-11-07)

GhostTrace (`gt-db`) and the support target (`lab-db`) use separate
PostgreSQL instances/roles in Compose. Tests run on a real PostgreSQL 16
started by `pgserver` (no Docker), via the real Alembic migrations; a
migration test also applies the schema on SQLite. JSON columns are JSONB on
PostgreSQL (vendored LayerTrace queries use JSONB operators) and JSON on
SQLite; timestamps are normalised to UTC on both.
