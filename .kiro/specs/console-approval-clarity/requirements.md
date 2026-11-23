# Requirements Document — Console approval clarity (owner findings from GT-F001 runs 3–4)

> Written in a Claude Code session on 2026-11-23 **before** the implementation, from four problems
> the owner hit while approving real GT-F001 patches in the console (runs 3 and 4,
> `docs/evidence/lab-2026-11-23/SUMMARY.md`). `tasks.md` is updated as tasks are done.

## Introduction

The owner approves patches in the console and must be able to check what they approve. During runs
3 and 4 four things got in the way: the digest was shown truncated (and the patch API answers 401 to
the console's session, so the full value was unreadable); the only time shown on an approval was its
expiry, unlabelled; the incident timeline showed nothing between "awaiting approval" and the end;
and a diff displayed line 76 for a change on line 79 because the model's hunk header was wrong.

## Requirements

### Requirement 1 — The full digest is shown and can be copied

1. The patch page SHALL show the full `sha256:<64 hex>` digest of the patch, selectable and with a
   copy button, both in the patch facts and in the approve confirmation.
2. The value shown SHALL be the patch's `diff_digest` from the API — the value the approval request
   sends and the server binds the approval to; each approval row SHALL show its own bound digest in
   full, so the owner can compare the two.

### Requirement 2 — Decision time and expiry are distinct

1. Each approval row SHALL show the decision time (`created_at`) labelled as such, and the expiry
   (`expires_at`) labelled as expiry; a consumed approval SHALL also show when it was consumed.
2. Times SHALL keep showing the viewer's time zone by name.

### Requirement 3 — The incident timeline shows approval and Lab apply from the audit log

1. The incident timeline SHALL include, for every patch of the incident, the hash-chained audit
   records of its approval decisions (approved, rejected, cancelled, expired, revoked), its Lab apply
   request and every Lab apply state change (committed … business_recovered, failed, rolled back),
   and the apply result.
2. Each such item SHALL come from an `audit_events` row (its time, actor, action, decision) and
   carry `ref: "audit:<seq>"`; the console SHALL NOT synthesise any state.

### Requirement 4 — Displayed line numbers come from the real file, not the model's hunk header

1. WHEN a candidate patch passes every gate THEN the stored diff SHALL be the one git renders after
   applying the candidate in the throwaway worktree at the baseline (real hunk headers); the digest,
   verification and Lab apply SHALL all use that stored diff.
2. The rendered diff SHALL change exactly the same files with the same additions and deletions as
   the submitted one; otherwise the patch SHALL be refused (fail closed).
3. The submitted diff's digest and any hunk headers that git corrected SHALL be kept in the patch
   provenance.

## Requirements added 2026-11-23 after GT-F001 run 5 (owner observations 5–8)

### Requirement 5 — Timeline items show their audit reference

1. Each timeline item with a reference SHALL display it (`audit:<seq>`, `event:<id>`), so the raw
   audit record can be traced.

### Requirement 6 — Raw diff view

1. The patch diff SHALL offer a raw view showing the stored text exactly (git headers, `index`
   lines and hunk headers included) — the bytes the SHA-256 digest is computed over — next to the
   existing table view.

### Requirement 7 — The timeline shows the state at the time of the event

1. GhostTrace's own lifecycle items (incident detected and transitions, diagnosis revisions, LLM
   fusion, reproductions, patches, verifications, approvals, Lab apply) SHALL each be one
   `audit_events` row, showing the decision recorded in that row (patch created → `proposed`); the
   current state of the object SHALL NOT be used for any past item.
2. The LLM fusion step SHALL write its own audit record (`diagnosis.llm_fused`: status, agreement,
   resulting rule assessment).
3. Alerts SHALL appear as "fired" at their recorded start and, when they have a recorded end, as a
   separate "resolved" item at that end (LayerTrace alert rows carry these times; there is no
   GhostTrace audit record for alert lifecycle).

### Requirement 8 — Rule evidence level and LLM agreement are told apart

1. The diagnosis view SHALL show the rule evidence level (assessment, top rule support level, the
   top rule's missing evidence) separately from the LLM result (`agrees_with_rules`,
   `different_location`, `rules_insufficient`, or the model status), and say that `partial` grades
   the rule evidence, not the model.

## Requirement added 2026-11-23 after the owner noticed run 5's alert closing during the fault

### Requirement 9 — An alert recovers only on a business success of the operation that failed

Found on the lab host: every R10 alert of GT-F001 runs 3–5 was resolved ~18 s after firing by a
`/health` 200 of the same service (`recovery_route: "/health"`), and the recovery gate then set the
incident `state` to `resolved` (runs 3/4/5 at 01:20:21 / 01:34:47 / 02:08:15) while
`/orders/1001` still returned 500. The workflow only reached `resolved` after `business_recovered`,
because that step also requires the applied patch; the incident `state`/`resolved_at` were wrong.

1. A GhostTrace alert (R10/R11/R12) SHALL resolve only when the same service (project + service
   name) completes the operation named by the alert's source event — its MCP tool, else its HTTP
   route — with a 2xx/3xx after the alert started. A health check, another route or tool, another
   service, or a 4xx SHALL NOT resolve it. The instance may differ: Lab apply deploys the fix as a
   new container (a new instance identity), and its success on the failed operation is the business
   recovery; the alert keeps the instance that failed and records the recovering one.
2. An alert whose source event names no operation SHALL NOT be resolved from spans (fail closed).
3. A resolved alert (and its correlated children) SHALL record the recovering event and operation,
   and the timeline SHALL name it ("resolved (success on /orders/1001)").
4. Consequently the incident recovery gate (vendored LayerTrace `evaluate_recovery`, unchanged) can
   no longer pass on a health check, and a live fault can no longer close as "recovered on its own".

## Requirement added 2026-11-23 after GT-F001 run 6 (owner: core showcase scenario)

### Requirement 10 — The patch page shows which real failed verification a patch was written from

In run 6 the LLM's v1 renamed a public field and failed real verification; v2 was generated with
v1's failing checks as feedback and passed. The server records this in
`model_provenance.verification_feedback` (`[{patch_id, version, verification_id, result}]`), but the
console shows only two unrelated patches, so the correction is invisible to the approver.

1. A patch whose `model_provenance.verification_feedback` is not empty SHALL show, on its page, each
   earlier patch version it was given, that version's verification result, execution mode and
   reasons (read from the verification record), with links to both.
2. A patch whose failed verification was given to a later patch of the same incident SHALL show which
   version read it, with a link. This is read from the later patch's recorded provenance, never
   inferred from order, status or time.
3. Patches with neither SHALL show nothing new. The page SHALL say that only real failed
   verifications of the same diagnosis are fed back, as untrusted data.
4. Approval and apply flows SHALL NOT change.

## Requirement added 2026-11-23 after GT-F001 run 7 (owner: approved after the TTL restore)

### Requirement 11 — Approval is offered and accepted only while the lab still runs the patch's baseline

Run 7: the watchdog restored the experiment at its deadline (07:22:16–31Z, audit 1464–1472). Neither
the patch page nor the incident page said so, the approve button stayed enabled, and
`decide()` accepted an approval at 07:32:41Z (audit 1473) for a baseline the lab no longer ran. Only
`apply-to-lab` checked the baseline; it revoked the approval (audit 1474) but left the patch
`approved_for_lab`, so the patch and incident still read "approved" / "awaiting approval". Nothing was
applied.

1. `POST /patches/{id}/approvals` with `approved` SHALL be refused (409 `baseline_changed`, no
   approval row, patch unchanged) when the lab repository HEAD is not the patch's `source_commit`;
   an unreadable lab repository SHALL refuse it too (fail closed). Rejecting stays allowed.
2. When apply-to-lab revokes an approval because the baseline changed, the patch SHALL return to
   `proposed` in the same transaction, as an expired or cancelled approval already does.
3. `GET /patches/{id}` and `GET /incidents/{id}/patches` SHALL return `baseline_state`: the lab HEAD,
   whether it is the patch's baseline, and the Fault Lab experiment that injected that baseline
   (id, status, deadline, restore reason), read from the database and the lab repository.
4. The patch page SHALL show the experiment deadline while it runs, and, when the baseline is no longer
   current, say so (experiment restored / expired, lab HEAD vs baseline) and disable approve and
   apply. The incident page SHALL show the same notice while its workflow awaits approval of such a
   patch. The server checks (1) and the apply check stay authoritative.
5. Existing records are not rewritten (run 7's patch stays `approved_for_lab` with a revoked approval;
   the console shows the notice for it).

## Requirement added 2026-11-23 for the owner's strict GT-F001 acceptance (task A: strict 5/5)

### Requirement 12 — Every GT-F001 lab run gets a machine-checked strict verdict

The owner counts a run only if it passes all of: (1) real injected fault with HTTP 500 on the Order
API; (2) R10 alerts fire and the incident stays open until the apply; (3) LLM root cause and LLM patch;
(4) real sandbox reproduction and verification; (5) the owner approves and applies before the
experiment deadline; (6) the Order API answers 200 after the fix (runner replays on the patched
container, signed, and the driver's own probe before any restore); (7) the alerts are closed by the
failed business route, not `/health`; (8) the incident resolves after `business_recovered` and after
the 60 s stable window, and the lab restore is verified and signed. `finish` only checked (5)/(6) and
the restore.

1. `driver.py finish --kind ai` SHALL compute these checks from the live API and the run's evidence,
   record each check with the values it compared, and write `strict.verdict` STRICT_PASS / STRICT_FAIL
   next to the existing PASS/FAIL (unchanged).
2. `driver.py strict-check --run N` SHALL re-check a finished run without modifying its evidence file
   (writes `<kind>-<N>-strict.json`).
3. The incident API SHALL return `resolved_at` (incident state time), which check (2) needs.
