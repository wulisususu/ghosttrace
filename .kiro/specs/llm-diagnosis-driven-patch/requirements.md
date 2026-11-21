# Requirements — Patch generation driven by a validated LLM diagnosis (P0-1)

> Written in a Claude Code session on 2026-11-21 before the implementation, at the owner's request
> ("完成 RL-15 的 LLM 诊断驱动补丁修复流程，人工审批由我完成"). Branch `feat/llm-diagnosis-driven-patch`,
> based on `feat/rca-causal-evidence` (it relies on that branch's causal validation).

## Problem
RL-15 requires an LLM diagnosis to feed the patch that is then verified, approved and applied. Today
`repair/generator.py` always builds the patch prompt from `diagnosis.hypotheses[0]`, the rules' top
hypothesis: an accepted LLM hypothesis is stored next to it but never reaches patch generation, and
the patch does not record which diagnosis it was based on. The RL-15 run 2 "AI repair" therefore
used the rules' diagnosis (`generated_by` stayed `rules_only`).

## Requirements
1. **Basis selection.** Patch generation SHALL use an accepted LLM hypothesis as its diagnosis basis when
   the RCA agreement is `agrees_with_rules` or `rules_insufficient`; among accepted ones, the raising
   frame comes first, then its direct caller. Otherwise the rules' top hypothesis is the basis. A
   rejected LLM hypothesis is never a basis. An LLM hypothesis that disagrees with a supported rules
   location (`different_location`) is not a basis (rules are authoritative).
2. **Provenance.** Every patch (LLM or human) SHALL record `model_provenance.diagnosis_basis`
   (`source` rules|llm, `hypothesis_id`, `code_location`, `agreement`, `diagnosis_generated_by`), and the
   audit event `patch.created` SHALL carry the basis source and hypothesis id.
3. **Untrusted model text.** The LLM hypothesis' summary and recommended action SHALL reach the patch
   model only inside the untrusted-data delimiters; the instructions do not change.
4. **Same gates.** The basis location SHALL pass the same scope check as today (allowed paths, regular file
   at the baseline); diff policy, clean apply, AI Aegis scan, sandbox verification and human approval are
   unchanged. No new way to skip a gate.
5. **Visibility.** The patch API exposes the basis (already part of `model_provenance`); the console patch
   page shows "Based on: LLM diagnosis llm_001 (validated, raising frame)" or "rules R10".

## Out of scope
Lab runs (need owner authorisation); prompt changes beyond adding the basis block.
