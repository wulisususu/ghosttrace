# Tasks — llm-diagnosis-driven-patch

- [x] 1. `repair/basis.py` + unit tests
- [x] 2. Generator uses the basis (prerequisites, context, provenance, audit)
- [x] 3. Integration tests (LLM basis, rules fallback, rules_insufficient)
- [x] 4. Console: show the basis on the patch page (en/zh)
- [x] 5. Full suite, lint, types, ledger, secret scan; branch pushed, remote CI — PASS: GitHub Actions run 44982487676 on 779891b (2026-11-22)
- [x] 6. RL-15 lab run: LLM diagnosis → patch → real verification → owner approval → apply — PASS 2026-11-23 (`docs/evidence/lab-2026-11-23/ai-3.json`, again `ai-4.json`): basis `llm_001` (raising frame, agrees with the rules), reproduction real 3/3 KeyError, LLM patch v1 verified real and attested (before 1/0, after 2/0, regression 5/0), owner approved and applied in the console (approved_at 01:27:07Z), Lab apply `business_recovered`, incident `resolved`, experiment restored and attested. Rehearsal record kept: `docs/evidence/lab-2026-11-22/rehearsal-ai-2.json`
