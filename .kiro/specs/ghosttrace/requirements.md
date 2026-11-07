# GhostTrace requirements (EARS form, mapped to PRD FR-IDs)

> Source: PRD v1.0. Created by the Claude Code development agent as the
> starting spec; to be iterated in Kiro (see docs/kiro-usage.md).

- R-01 (FR-01) WHEN an operator registers a target THEN the system SHALL store its kind (`langgraph`|`generic_otel`), environment (`lab`|`production`), code location and allowed repair paths, and SHALL scope all data to its project.
- R-02 (FR-02) WHEN telemetry arrives THEN the system SHALL redact prohibited keys and secret values before persistence and SHALL store source, source_ref, observed/ingested time, trace/span/task ids, service instance and payload digest idempotently.
- R-03 (FR-02) WHEN a data source has not reported within its staleness window THEN the system SHALL display it as `stale`/`disconnected` and SHALL NOT report the target healthy.
- R-04 (FR-03) WHEN GT-F001 is triggered THEN the system SHALL correlate the same task's API exception and MCP/agent failure into one incident using explicit trace/task ids before time-window heuristics.
- R-05 (FR-03) WHEN an incident changes workflow status THEN the system SHALL record actor, time and basis and SHALL reject transitions not allowed by the state machine.
- R-06 (FR-04) WHEN a diagnosis is requested THEN the system SHALL run deterministic rules first and SHALL output supporting evidence, contradicting evidence, missing evidence and an assessment of `supported|partial|insufficient_evidence|contradicted`.
- R-07 (FR-04) IF an LLM hypothesis cites an evidence id that does not exist in the same project and window THEN the system SHALL NOT mark it `supported`.
- R-08 (FR-05) WHEN a reproduction runs THEN the system SHALL bind it to a manifest (code SHA, lock digest, image digest, input, fault, seed, timeout), run it at least 3 times and mark unstable results `flaky`.
- R-09 (FR-06) WHEN a patch is generated THEN the system SHALL produce a unified diff limited to allowed paths and SHALL reject deletions, renames, binary, permission or dependency changes.
- R-10 (FR-07) WHEN a patch is verified THEN the system SHALL require before-fail, after-pass and independent regression success on the same manifest; simulated runs SHALL never be reported as verified.
- R-11 (FR-08) WHEN a patch is applied to the lab THEN the system SHALL require an unexpired, unconsumed approval bound to the patch digest, version, target and unchanged baseline SHA.
- R-12 (FR-09) WHEN a tool call is denied by the security provider THEN the tool SHALL NOT execute; IF the provider is unavailable THEN sensitive tools SHALL be denied.
- R-13 (FR-10) The console SHALL show source, time and real/simulated status for every state.
- R-14 (FR-11) The audit log SHALL be append-only and hash-chained with a verification endpoint.
