# ADR-0018: Accept the measured upstream reuse ratio for the release

- Status: accepted (2026-11-26, owner decision)
- Related: ADR-0002 (upstream integration modes), task 27 in `.kiro/specs/ghosttrace/tasks.md`,
  `docs/upstream-integration.md#reuse-ratio`

## Context

The project rules target a 65–75 % share of upstream code. `scripts/reuse_ledger.py` measures it in two scopes:
the whole `src/ghosttrace` tree, and the core-engine scope of rules §2.3. The core scope covers ingestion,
correlation, diagnosis, reproduction, repair, verification, policy, audit, lab and jobs, and leaves out `api/`,
`cli.py` and `config.py`.

The whole-tree share has been below the band since M13. The reason is GhostTrace's own HTTP API layer and the
review fixes, which have no upstream equivalent. The work packages of 2026-11-25 added more original code:

- A: workflow reconciliation;
- B: historical alerts and the `contained` state;
- C: console acceptance;
- D: the LayerTrace adapter fixes;
- the P0 commit-before-response fix.

At `3eb5e73` (`main`, integration CI 45741183169):

| Scope | Upstream share | Band |
|---|---|---|
| Whole tree | 57.6 % | below 65–75 % |
| Core (§2.3) | 65.1 % | inside |

Task 27 left the choice of scope to the rules owner.

## Decision

The owner accepts both measured figures for the release as they are. No code is reclassified, vendored or
rewritten to move either number. The ledger keeps recording both scopes, and `--check` keeps enforcing the
provenance headers.

## Consequences

- Both numbers are reported, without a target claim, in `docs/upstream-integration.md` and
  `docs/limitations.md`.
- New original code may lower the share further. That is recorded, not compensated.
- The other decisions in task 27 are separate and still open: ledger additions, ADR-0011, -0012, -0013 and
  -0016, and the single-VM deviation from ADR-0007.
