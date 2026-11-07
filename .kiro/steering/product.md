# Product steering — GhostTrace

GhostTrace is an evidence-driven failure diagnosis, reproduction and verified
repair lab for AI Agents. First target: an AI Customer Support Agent
(LangGraph + MCP + FastAPI + PostgreSQL) in `examples/customer-support-agent/`.

- Baseline: `GhostTrace_PRD_v1.0_2026-11-08.md`; plan:
  `docs/plan/implementation-plan.zh-CN.md`; progress:
  `docs/plan/development-progress.md`.
- Built on LayerTrace (cross-layer evidence/diagnosis, vendored) and AI Aegis
  (tool-execution security, pinned dependency). Never present their
  capabilities as GhostTrace inventions (`docs/upstream-integration.md`).
- English UI/README; Chinese development docs.
