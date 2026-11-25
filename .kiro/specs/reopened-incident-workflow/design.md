# Design — Reopened incident workflow follows the recovery gate

## Where

- `src/ghosttrace/incidents/workflow.py`
  - `ALLOWED["investigating"]` gains `resolved`.
  - New `check_resolution(incident, target)`: target `resolved` requires `incident.state == "resolved"`.
    `transition()` calls it after `check()`.
- `src/ghosttrace/incidents/detection.py::sweep_incident_recovery`
  - After the vendored `evaluate_recovery` passes, a workflow in `investigating` goes through
    `_resolve_investigation`.
  - A second pass over `state = resolved AND workflow_status = investigating` does the same. It covers incidents
    resolved before the sync existed, and any other path to that shape.
- `_resolve_investigation(session, incident)`
  - Refreshes the row, since another session may have moved the workflow.
  - Reads the latest `incident_transitions` row and acts only if it is the entry into `investigating`, created at or
    before `incident.resolved_at`.
  - Then transitions to `resolved` with the reason and basis of requirement 1.1.

## Why not other options

- **Allow `investigating → resolved` without the guard:** an internal caller could then mark an open incident
  resolved. The guard ties every `resolved` to the vendored gate (requirement 2.1).
- **Sync every workflow state:** a repair in progress (patch proposed, verifying, …) is real work whose outcome the
  console must keep showing. Closing it because the alerts recovered would hide that. Only an investigation that
  produced nothing yet is closed.
- **Time check on `resolved_at`:** without it, the sweep would immediately undo an operator's post-mortem on a
  resolved incident (requirement 1.3).

## Tests

`tests/integration/test_incident_reopen_workflow.py` (4, PostgreSQL, real agent + MCP server through ingestion):

1. Reopen, then recover: the workflow ends in `resolved`, with transition basis `reopened: true`.
2. The vendored gate alone leaves `resolved/investigating`; the next sweep syncs it.
3. Without the gate: API 422, and `workflow.transition` raises `TransitionError`.
4. An investigation started after recovery stays `investigating`.
