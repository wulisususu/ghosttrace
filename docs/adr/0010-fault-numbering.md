# ADR-0010: Fault scenario numbering

- Status: accepted (2026-11-07)

The PRD numbers faults GT-F001 code exception, GT-F002 connection refused,
GT-F003 HTTP 503, GT-F004 prompt injection, GT-F006 tool loop. The
continuous-development brief lists "GT-F003: Agent tool-call loop". To stay
within both documents, GhostTrace keeps the PRD numbering and implements
**both** GT-F003 (HTTP 503, rule R12) and GT-F006 (tool loop, rule R13).
GhostTrace rule ids are `R10`–`R14` so they validate against the unmodified
LayerTrace rule schema (`^R(?:0|[1-9][0-9]*)$`).
