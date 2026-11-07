# Architecture steering

- One Python namespace `ghosttrace` (ADR-0001). Vendored LayerTrace code in
  `src/ghosttrace/_vendor/layertrace/` runs against GhostTrace models through
  shims (ADR-0002). AI Aegis is `ai-aegis==1.0.3`, called in-process (ADR-0003).
- External capabilities sit behind protocols in `src/ghosttrace/domain/ports.py`
  (TelemetryProvider, IncidentRepository, DiagnosisEngine, SecurityProvider,
  LLMProvider, LabRunner, FaultInjector, PatchGenerator, PatchVerifier,
  ApprovalService). No business logic calls Docker, a model vendor or an agent
  framework directly.
- Long work runs as jobs (PostgreSQL lease queue). Docker work runs only on the
  remote trusted runner (ADR-0007), which pulls typed jobs.
