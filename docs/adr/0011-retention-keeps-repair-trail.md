# ADR-0011: Retention keeps diagnoses that repairs depend on

- Status: accepted by the development agent; **awaiting confirmation by the rules owner** (rules §2.2.2)
- Date: 2026-11-08

## Context

Rules §3.1 L18 require LayerTrace's `retention.py` (adapted). Upstream deletes
every diagnosis older than `retention_diagnosis_days` (default 30). In
GhostTrace a diagnosis can be the parent of patch candidates
(`patch_candidates.diagnosis_id ON DELETE CASCADE`), whose verifications and
approvals hang off the patch, and of reproductions (`ON DELETE SET NULL`).
PRD §11.5 and rules §3.2 A8 require approval and repair records to be kept
(never deleted). Deleting such a diagnosis would silently destroy or orphan
that trail.

## Decision

`ghosttrace/worker/retention.py` keeps upstream behaviour (same settings
names and defaults, evidence `source_expired` marking, event deletion) with
one change: diagnoses older than the cut-off that are referenced by a patch
candidate or a reproduction are kept and counted in
`kept_referenced_diagnoses`. Unreferenced old diagnoses are deleted exactly as
upstream. The upstream test (`tests/integration/test_retention.py`) is ported
and passes unchanged in substance; a second test covers the kept case.

## Consequences

- The repair/approval/audit trail survives retention.
- Storage for old incidents that reached patching grows without bound; an
  explicit archive/export procedure is future work (`docs/limitations.md`).
