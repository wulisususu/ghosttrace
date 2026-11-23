# Design — Console approval clarity

- **Canonical diff** (`repair/workspace.py::apply_and_render`, `repair/generator.py`): the existing
  throwaway worktree that computes before/after contents for the AI Aegis scan also stages the
  changed paths and renders `git diff --cached` (`--no-color --no-ext-diff --no-renames -U3`,
  `a/`/`b/` prefixes). `evaluate_candidate` compares the rendered diff's per-file stats with the
  submitted one (mismatch → violation) and returns it as `facts["canonical_diff"]`. `_store` stores
  the canonical text and digests it; provenance gets `diff_canonicalization: {submitted_digest,
  changed, corrected_hunks: [{file, submitted_old_start, actual_old_start}]}`. Human patches take the
  same path. Existing patches are not rewritten.
- **Timeline** (`incidents/repository.py::timeline`): per patch, select `audit_events` with
  `entity_type='patch'` and an approval / apply action, plus `entity_type in ('approval','lab_apply')`
  for that patch's approval and apply ids. Items: `kind` `approval` or `lab_apply`, title from the
  action and decision, `source` the actor, `ref: audit:<seq>`, `detail` {action, decision}.
- **Console** (`apps/web`): a `Digest` component (full value, wraps, copy button with fallback);
  approval rows list decision time, expiry, consumed time and the bound digest with labels; the
  approve confirmation shows the full digest. Timeline tones for the new kinds.
- **Feedback chain** (R10, `apps/web/src/pages/Repair.tsx::FeedbackChain`): reads
  `model_provenance.verification_feedback` of the patch (written from) and of the incident's other
  patches (`GET /incidents/{id}/patches`, read by). Each fed-back verification is loaded with
  `GET /verifications/{id}` for its result, mode and reasons. No API change; renders nothing when
  both lists are empty.
- **Baseline guard** (R11, `approval/service.py`): `lab_baseline(session, patch)` reads the target's
  lab HEAD (`LabRepo.head()`, GitError → not current) and the newest experiment of that target whose
  `inject_result.faulty_commit` is the patch's `source_commit`. `decide(approved)` refuses when not
  current; the apply-time revoke also moves the patch `approved_for_lab → proposed`. `PatchOut` gains
  optional `baseline_state`, filled by the patch detail and incident patch list routes (one HEAD read
  per request). Console: `BaselineNotice` on the patch page (deadline while running; restored/expired
  notice + disabled approve/apply otherwise) and on the incident page while awaiting approval.
