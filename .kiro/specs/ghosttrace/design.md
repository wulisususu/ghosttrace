# GhostTrace design (summary)

See `docs/architecture.md` for the full design. Key points:

1. Target emits OTel spans + structured task events → `POST /api/v1/otlp/v1/traces`
   and `/api/v1/telemetry/events` → redaction (LayerTrace `redact_attributes` +
   AI Aegis masking) → `events` (LayerTrace-compatible schema).
2. Topology/identity via vendored LayerTrace inventory (container id + start
   time); task projection and event alerting create alerts/incidents.
3. Diagnosis = vendored LayerTrace revision service + rules R0–R4 (upstream) +
   R10–R14 (GhostTrace evaluators, same interface) + optional LLM hypotheses
   validated deterministically.
4. Reproduction / verification / lab actions are typed runner jobs; the remote
   runner executes them in Docker; FakeRunner is simulated.
5. Security: AI Aegis pre-tool pipeline + permission engine + Guardian at the
   tool execution boundary; approvals and audit adapted from AI Aegis.
