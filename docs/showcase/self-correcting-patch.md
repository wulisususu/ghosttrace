# Showcase scenario: a wrong AI patch is rejected by real verification, then corrected from the failure

Status: **core showcase scenario for Kiroween 2026 · Frankenstein** (owner decision, 2026-11-23).
Source of truth: GT-F001 run 6, `docs/evidence/lab-2026-11-23/ai-6.json` and
`ai-6-server-records.json` (real lab run, owner approval, every result `mode: real`).

## The story in one line

The model wrote a patch that looked right and broke the public API; GhostTrace's real sandbox
verification refused it; the next generation read the real failing test and fixed only the line that
was wrong; that version passed, a human approved it, and the business request recovered.

## Why it belongs in the Frankenstein entry

It is the point where the stitched parts check each other instead of trusting each other
(project rules §3.3, §4):

| Part | Upstream / original | Role in this scenario |
|---|---|---|
| Evidence-scoped diagnosis (R10, evidence records, immutable revisions) | built on LayerTrace (Apache-2.0) | Locates `repository.py:79` from the real stack; rule evidence `partial` |
| LLM root cause and patch generation | GhostTrace original (O2, O4) | Hypothesis agrees with the rules; writes v1 and v2 |
| Diff canonicalization through git | GhostTrace original (O4) | Stores git's real rendering; corrected v1's hunk header 74 → 76 |
| Static risk scan, path checks | integrates AI Aegis (A9, A10) | v1 and v2 risk `none`: the scan does not judge correctness — verification does |
| Dual-track sandbox verification, signed results | GhostTrace original (O5) | v1 FAILED, v2 PASSED, both attested by the runner key |
| Failure feedback into regeneration | GhostTrace original (`repair/generator.py::_verification_feedback`) | Real failing checks of v1 go into v2's prompt, as untrusted data |
| Human approval bound to the digest, Lab apply saga | GhostTrace original (O6) on adapted AI Aegis JIT bounds (A8) | Owner approves v2 only; apply proves business recovery |

Innovation claims may point only at the original rows and at the combination (rules §5.4).

## What happened (run 6, 2026-11-23, UTC)

| Time | Audit | Step |
|---|---|---|
| 04:23:10 | — | GT-F001 injected (faulty commit `a561324`, attested) |
| 04:23:17 | — | `GET /orders/1001` → HTTP 500 `KeyError`; R10 alerts fire |
| 04:23:29–36 | 1376, 1377 | Diagnosis rev 1: rule evidence `partial`; LLM `agrees_with_rules` |
| 04:23:50 | 1383 | Reproduction real, 3/3 `KeyError` |
| 04:24:14 | 1386 | **Patch v1** (LLM): `"tracking_status": row["tracking_status"]` — renames a public response field |
| 04:24:46 | 1394, 1395 | **Verification FAILED (real)**: after 1/1, regression 4/1 (`test_order_lookup_succeeds_with_correct_shipping_status`); incident back to `patch_proposed` by `ghosttrace:verifier`; v1 `superseded` |
| 04:24:53 | 1397 | **Patch v2** (LLM, `verification_feedback: [v1 FAILED]`): `"shipping_status": row["tracking_status"]` |
| 04:25:23 | 1404–1406 | **Verification PASSED (real)**: before 1/0, after 2/0, regression 5/0 → `awaiting_approval` |
| 04:30:46 | 1407 | Owner approves v2 (digest `sha256:749bb4c2…bed91`, expires 04:45:46) |
| 04:31:12 | — | Alerts resolve on a 200 of `/orders/1001` from the patched container |
| 04:31:18 | 1416–1419 | Lab apply `business_recovered` (3/3 replays 200, tests 2 + 5 passed) |
| 04:32:19 | 1420 | Incident `resolved` |

From injection to a verified patch: 2 min 13 s. Every row above is in the incident timeline with
its `audit:<seq>` reference.

## Exactly what is automatic (say it this way, nothing more)

- **Automatic, server side:** the real verification verdict; moving the incident back to
  `patch_proposed` on FAILED; marking v1 `superseded`; putting v1's diff, verdict reasons and the
  failing test lines into the next generation's prompt (up to 2 failed versions,
  `FEEDBACK_MAX_PATCHES`), marked as untrusted data; recording which failures were used
  (`model_provenance.verification_feedback`).
- **Requested by a client:** the next generation itself. In run 6 the lab driver
  (`scripts/lab/driver.py`, operator role, at most 3 versions) called
  `POST /api/v1/diagnoses/{id}/patches` again. GhostTrace has no server-side "regenerate on failure"
  policy today, and the console has no generate button.
- **Human only:** approval and Lab apply. The agent cannot approve its own patch.

So the accurate claim is "the AI corrected its patch from the real verification failure", not
"GhostTrace autonomously retries until it passes".

## How to show it

1. Incident timeline: audit 1386 → 1394 → 1397 → 1404 (v1 proposed, FAILED, v2 proposed, PASSED).
2. Patch v1 page: `superseded`, its verification FAILED with the failing regression test, Raw diff.
3. Patch v2 page: "Written after a failed real verification" (v1, FAILED, real, reasons), one-line diff
   at line 79, verification PASSED, full digest, approval row.
4. The recovery: alerts resolved by `/orders/1001`, not by `/health`; incident resolved after apply.

Use the run 6 records or a fresh real run in which it happens. The model's first patch is correct in
most runs (runs 3, 4, 5 had no failed version), so this cannot be scheduled for a live demo. Do not
stage it: a human-written wrong patch goes through `/patches/manual` and is labelled
`generated_by: human`; it must never be presented as an AI mistake.

## Gaps to close before recording

1. ~~The patch page does not show `verification_feedback`.~~ Done on `feat/console-approval-clarity`
   (`65b2255`, CI 45123864509, deployed 2026-11-23): v2's page lists v1 with its real FAILED verification
   and reasons; v1's page says its failure was given to v2. Rendered-page check on the live site: owner.
2. Regeneration is triggered by a client. A server-side policy (bounded versions, real FAILED only,
   never simulated) would let the claim say "automatic" — owner decision.
3. Occurrence rate: 2 of 7 owner-approved runs (runs 6 and 10; none in 3, 4, 5, 8, 9). Report it as it is.

## Second occurrence: GT-F001 run 10 (2026-11-23, UTC)

Same mistake, same correction, on a fresh fault (faulty commit `da97b28`), with the console feedback
chain live (spec console-approval-clarity R10). Evidence: `docs/evidence/lab-2026-11-23/ai-10.json`
(PASS, STRICT_PASS on all 10 owner criteria).

| Time (audit) | Step |
|---|---|
| 09:00:23 | GT-F001 injected (attested); `/orders/1001` → HTTP 500 |
| 09:01:25 (1611) | Patch v1 (LLM): `"tracking_status": row["tracking_status"]` — digest `sha256:f75e4b62…`, the same text as run 6's v1 |
| 09:01:54 (1619) | Verification FAILED (real, attested): after 1/1, regression 4/1; v1 `superseded` |
| 09:02:12 (1622) | Patch v2 (LLM, feedback: v1 FAILED, verification `45790a67…`); model hunk header 77 corrected to 76 by git |
| 09:02:43 (1629) | Verification PASSED (real, attested): 1/0, 2/0, 5/0 |
| 09:07:29 | Owner approves v2 (audit 1632) |
| 09:07:54 | Alerts resolved by `/orders/1001` from the patched container |
| 09:08:00 | Lab apply `business_recovered` (audit 1641–1644) |
| 09:08:55 | Incident resolved (audit 1645), 61.4 s after the alerts closed |

Pages to show (owner-checked on the live console):
`https://gt.wulisu.top/patches/beeeba01-0d92-4706-832d-0a7a19c8fa89` (v2: "Written after a failed real
verification", v1 failed / real, both reasons), `https://gt.wulisu.top/patches/482c6ef4-19ba-429a-84bd-ece4f22dafe9`
(v1, superseded, read by v2), `https://gt.wulisu.top/verifications/45790a67-a972-42b2-8315-ab21adbcf5b0`
(the failed verification). The model making the same wrong first attempt twice is itself worth
stating: the verification gate, not the model, is what keeps the public API intact.
