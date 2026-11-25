# Requirements Document — Reopened incident workflow follows the recovery gate

> Written in a Claude Code session on 2026-11-24, after GT-F002 run 4, for the owner's item 2:
> "修复 reopened Incident 已 resolved 但 workflow 仍为 investigating 的状态同步问题，增加回归测试".

## Introduction

GT-F002 run 4 (2026-11-24) reused the agent's R3 incident `95dffeea` (same fingerprint as in run 3). Run 4's fault
reopened it: LayerTrace set `state: open`, and GhostTrace moved the workflow `resolved → investigating` ("same
fingerprint fired again after resolution").

After the fix, every alert recovered on its own evidence, and LayerTrace's recovery gate set `state: resolved` at
02:03:49Z. The workflow stayed `investigating`: `sweep_incident_recovery` finishes the workflow only from `detected`
(transient recovery) or `awaiting_approval` (approved patch applied). The console showed a recovered incident as
still under investigation.

## Requirements

### Requirement 1 — The workflow follows the gate for an investigation that the recovery ended

1.1 When the recovery gate resolves an incident whose workflow is `investigating`, and the incident entered
    `investigating` before the recovery, the workflow moves to `resolved`. This applies to a reopen, or to a diagnosis
    that started on the open incident.
    - The actor is `ghosttrace:recovery`.
    - The reason says the incident recovered after a reopen (or during investigation), before any reproduction or patch.
    - The basis records `resolved_at`, `investigating_since` and `reopened`.
1.2 An incident the gate already resolved while its workflow stayed `investigating` is synced by the next sweep under
    the same rule. Example: run 4's `95dffeea`, resolved before this fix existed.
1.3 An investigation started *after* the recovery is not overridden. Example: an operator moves a resolved incident
    to `investigating` for a post-mortem.
1.4 Other workflow states are unchanged by the gate: reproduced, patch_proposed, verifying, verified, blocked,
    failed, insufficient_evidence and cancelled.

### Requirement 2 — Only the gate resolves a workflow

2.1 `workflow.transition(..., "resolved")` is refused unless the incident's `state` is `resolved`, i.e. the vendored
    LayerTrace recovery gate passed. This applies to every caller, manual or automated.
2.2 The manual transition API keeps refusing `resolved` as a target. Its schema does not offer it.

### Requirement 3 — Records and evidence

3.1 Historical experiment records and verdicts are not changed. A sync appends an `incident_transitions` row and an
    audit-chain event; it rewrites nothing.
3.2 Regression tests use the real agent and MCP server through ingestion. They cover reopen → recover → resolved,
    the stuck shape left by the gate, the refusal without the gate, and an investigation started after recovery.
