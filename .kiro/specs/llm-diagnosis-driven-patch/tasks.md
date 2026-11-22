# Tasks — llm-diagnosis-driven-patch

- [x] 1. `repair/basis.py` + unit tests
- [x] 2. Generator uses the basis (prerequisites, context, provenance, audit)
- [x] 3. Integration tests (LLM basis, rules fallback, rules_insufficient)
- [x] 4. Console: show the basis on the patch page (en/zh)
- [x] 5. Full suite, lint, types, ledger, secret scan; branch pushed, remote CI — PASS: GitHub Actions run 44982487676 on 779891b (2026-11-22)
- [ ] 6. RL-15 lab run: LLM diagnosis → patch → real verification → owner approval → apply — PARTIAL 2026-11-22 (`docs/evidence/lab-2026-11-22/rehearsal-ai-2.json`): basis `llm` (`llm_001`, raising frame, agrees with the rules), LLM patch v1 verified real and attested, stopped at `awaiting_approval` (rehearsal, restored). Owner approval + apply NOT_RUN
