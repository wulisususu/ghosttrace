# Design — llm-diagnosis-driven-patch

`repair/basis.py` (new, original): `diagnosis_basis(diagnosis) -> DiagnosisBasis` (pure function over the
stored diagnosis JSON; no model call, no I/O). Rules for picking are those of requirement 1; the
"raising frame" / "direct caller" order comes from the validator notes written by
`rca-causal-evidence`.

`repair/generator.py`:
- `_prerequisites` checks the basis location (was: rules top) for `application.code_exception`.
- `_context` writes `DIAGNOSIS BASIS: <source> <id>` and the location; for an LLM basis the summary and
  recommended action go into an `<<<UNTRUSTED_DATA source=llm_hypothesis:<id>` block.
- `generate_patch` / `submit_manual_patch` add `diagnosis_basis` to the provenance; `_store` adds the basis
  to the audit details.

Console: `apps/web` patch detail shows the basis line (en/zh dictionary keys).

Tests: unit for `diagnosis_basis` (all agreement values, rejected / accepted mixes, ordering); integration:
fake RCA model + fake patch model — the patch prompt carries the LLM summary inside the untrusted block,
provenance `source=llm`; with a rejected LLM hypothesis the basis is `rules`; with `rules_insufficient`
the patch is allowed only because the LLM location passed validation, and still passes every gate.
