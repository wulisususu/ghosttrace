# Lab evidence 2026-11-23 — GT-F001 real closed loops with owner approval (P0-3)

Lab host: EC2 single VM, owner-authorised session. Control plane and runner at `ec53e80`
(branch `feat/mcp-config-repair`, which contains this P0 branch). Model `deepseek-flash`. Driver:
`scripts/lab/driver.py ai-prepare --run N` (stops at `awaiting_approval`, never approves), then the
owner approves and starts Lab apply in the console, then `driver.py finish --kind ai --run N`.
Every file here is `mode: real`. Earlier records are kept where they were written: `ai-1` (FAIL,
2026-11-12) and `ai-2` (prepare only, 2026-11-13) on the lab host, the 2026-11-22 rehearsals in
`../lab-2026-11-22/`.

| File | Result | What happened |
|---|---|---|
| `ai-3.json` | **PASS** | GT-F001 injected 01:18:53Z (attested) → 3 probes HTTP 500 → incident R10 → diagnosis rules + LLM, location `repository.py:79` `build_order_view`, basis `llm_001` agrees with the rules → reproduction real 3/3 `KeyError` → LLM patch v1 (one line, `row["shipping_status"]` → `row["tracking_status"]`, risk none) → real verification PASSED, before 1/0, after 2/0, regression 5/0, attestation `verified` → `awaiting_approval` 01:20:31Z → **owner approved v1 and started Lab apply in the console** (approved_at 01:27:07Z; approval bound to digest `sha256:e7d14c1e…`, consumed by the apply) → apply `requested → committed → dispatched → deployed → health_verified → business_recovered` → `/health` 200, `/orders/1001` 200 → incident `resolved` → experiment restored, verified, attested. 10 min 49 s end to end. |
| `ai-4.json` | **PASS** | GT-F001 injected 01:33:14Z (new faulty commit `4eb65f2`, attested) → 3 probes HTTP 500 → incident R10 → diagnosis rules + LLM, `repository.py:79` `build_order_view`, basis `llm_001` agrees with the rules → reproduction real 3/3 `KeyError` → LLM patch v1 written afresh (same one-line change, risk none) → real verification PASSED, before 1/0, after 2/0, regression 5/0, attestation `verified` → `awaiting_approval` → **owner approved v1 and started Lab apply** (approved_at 01:39:48Z; owner checked the digest prefix `2992666fb9203e80` — the full value could not be shown, see observation 3) → apply `business_recovered` → `/health` 200, `/orders/1001` 200 → incident `resolved` → experiment restored, verified, attested. 9 min 12 s end to end. |
| `ai-5.json` | **PASS** | First run on the console-clarity deploy (`b1f608e`). Pre-flight: no live experiment, API/worker/runner up, LLM and AI Aegis connected, lab `/health` and `/orders/1001` 200. GT-F001 injected 02:06:44Z (faulty commit `4f6830c`, attested) → probes: 1 `ConnectError` while the container restarted, then 2× HTTP 500 → incident R10 → diagnosis rules + LLM, `repository.py:79` `build_order_view`, basis `llm_001` agrees with the rules (rule assessment `partial`: R10 support `medium`, missing "same-trace upstream failure confirming customer impact", because the probes call the Order API directly) → reproduction real 3/3 `KeyError` → LLM patch v1 (model text identical to run 4's, submitted digest `sha256:2992666f…`) stored as git's rendering (adds the `index` line; `corrected_hunks: []`), digest `sha256:749bb4c2f15f93ad0e77f93d984a4bf5662239f51b69d26ac4580236e5cbed91` = SHA-256 of the stored text → real verification PASSED, before 1/0, after 2/0, regression 5/0, attestation `verified` → `awaiting_approval` → **owner checked the full 64-digit digest on the risk card and in the approve confirmation, hunk `@@ -76,7 +76,7 @@`, line 79, +1/−1, then approved and started Lab apply** (approval rows: decided 10:11:38, expires 10:26:38, applied 10:11:56 UTC+8; approved_at 02:11:38Z) → apply `business_recovered` (attested, apply commit in lab history) → `/health` 200, `/orders/1001` 200 → incident `resolved` → experiment restored, verified, attested. The incident timeline appended approval (with the full digest), apply request, every apply step and the applied result live. |
| `ai-6.json` (+ `ai-6-server-records.json`) | **PASS** | First run on the alert-recovery fix (`f8027e7`, branch `feat/console-approval-clarity`). GT-F001 injected 04:23:10Z (faulty commit `a561324`, attested) → probes: 1 `ConnectError` while the container restarted, then 2× HTTP 500 → incident R10 → diagnosis rules + LLM, `repository.py:79` `build_order_view` (rule evidence `partial`, LLM `agrees_with_rules`, audit 1376/1377) → reproduction real 3/3 `KeyError` → **LLM patch v1 renamed the public response field** (`"shipping_status": row["shipping_status"]` → `"tracking_status": row["tracking_status"]`; model hunk header `@@ -74` stored as git's real `@@ -76`, `corrected_hunks: [74 → 76]`, the first live correction) → **real verification FAILED** (attested): before 1/0, after 1/1, regression 4/1 (`test_order_lookup_succeeds_with_correct_shipping_status`); GhostTrace moved the incident back to `patch_proposed` (actor `ghosttrace:verifier`, audit 1394/1395); v1 `superseded` → the driver requested the next generation; the server put v1's real failing checks into the prompt as untrusted data (`verification_feedback: [v1 FAILED, ba071119…]`) → **LLM patch v2** `"shipping_status": row["tracking_status"]` (one line, line 79, risk none, digest `sha256:749bb4c2f15f93ad0e77f93d984a4bf5662239f51b69d26ac4580236e5cbed91`, identical text to run 5's) → **real verification PASSED** (attested): before 1/0, after 2/0, regression 5/0 → `awaiting_approval` 04:25:23Z → **owner approved v2 and started Lab apply** (approved_at 04:30:46Z, expires 04:45:46Z, consumed 04:30:54Z) → apply `business_recovered` 04:31:18Z (attested; new container `af8fd7dd7795` at commit `e623151`; business stage: 3/3 replays of `GET /orders/1001` → 200, verification test 2 passed, regression 5 passed) → workflow and incident `resolved` 04:32:19Z → experiment restored by the TTL watchdog at 04:53:10–04:53:26Z (real, `restore_verified`, attested), because `finish` ran after the deadline (06:04Z). |
| `ai-7.json` (+ `ai-7-server-records.json`) | **NOT_COMPLETED (timeout)** | Pre-flight passed (deploy `65b2255`, 0 live experiments, 0 jobs, LLM / AI Aegis / runner connected, `/health` and `/orders/1001` 200). GT-F001 injected 06:52:13Z (faulty commit `28f0156`, attested; deadline 07:22:13Z) → 3 probes HTTP 500 → incident R10 (`cba93b58`) → diagnosis rules + LLM (rule evidence `partial`, LLM `agrees_with_rules`, audit 1443/1444) → reproduction real 3/3 `KeyError` → LLM patch v1 right first time (one line, line 79, digest `sha256:749bb4c2…bed91`, `corrected_hunks: []`) → real verification PASSED (attested): before 1/0, after 2/0, regression 5/0 → `awaiting_approval` 06:53:55Z. **Not approved before the deadline.** The TTL watchdog restored the experiment 07:22:16–07:22:31Z (audit 1464–1472; real, `restore_verified`, attested; restore commit `a2e0aa7`). The owner then approved v1 at 07:32:41Z (audit 1473) — the console showed no expiry and `decide()` did not check the baseline — and started Lab apply; the server refused it (`baseline_changed`, lab HEAD `a2e0aa7` ≠ approved baseline `28f0156`) and revoked the approval at 07:32:53Z (audit 1474). **No Lab apply was created; nothing was applied.** Left as recorded: patch `approved_for_lab` with a revoked approval (the apply-time revoke did not move the patch back), incident `open` / `awaiting_approval`, 3 R10 alerts firing (no `/orders/1001` request reached the restored container yet). `finish` not run: there is no apply to wait for. |

| `ai-8.json` (+ `ai-8-server-records.json`) | **PASS** | First run on the baseline guard (`0cb670e`). GT-F001 injected 07:52:56Z (faulty commit `d56daa0`, attested; deadline 08:22:56Z) → 3 probes HTTP 500 → incident R10 (`0d32cbfc`) → diagnosis rules + LLM (rule evidence `partial`, LLM `agrees_with_rules`, audit 1489) → reproduction real 3/3 `KeyError` → LLM patch v1 right first time (line 79, digest `sha256:749bb4c2…bed91`, `corrected_hunks: []`) → real verification PASSED (attested): before 1/0, after 2/0, regression 5/0 → `awaiting_approval` 07:54:24Z, patch `baseline_state.current=true`, experiment running → **owner checked the Runner page for restores and the patch page's deadline line, then approved v1** (approved_at 08:02:41Z, audit 1509; expires 08:17:41Z; consumed 08:02:53Z) and started Lab apply → runner job 08:02:54–08:03:17Z; patched container `order-api@354db18623e1` (commit `48b74cf`) first seen 08:03:07Z; business stage 3/3 `GET /orders/1001` → 200, verification test and regression passed; apply `business_recovered` (attested; audit 1518–1521 at 08:03:17Z) → all 3 R10 alerts resolved 08:03:12Z by `/orders/1001` from the patched container (alert instance `order-api@710ff42784b7`) → incident `resolved` 08:04:14Z (audit 1522) → `finish` 08:05:29Z, before the deadline: `/health` 200 and `/orders/1001` 200 at 08:05:31.74Z (the patched container; restore requested 08:05:31.76Z) → experiment restored 08:05:49Z (real, `restore_verified`, attested). |


Run 6 notes:

- **Incident stayed open during the live fault** (the finding below, fixed): both R10 alerts fired at
  04:23:17/18Z on the faulty container `order-api@e7b54c0730b1` and stayed `firing` through the lab's
  `/health` traffic until 04:31:12Z, when the apply saga's own business check got a 200 on
  `/orders/1001` from the patched container `order-api@af8fd7dd7795` (`recovery_route: /orders/1001`,
  `recovery_resource_id: 6b4b4625…`). Incident `resolved_at` 04:32:19Z is after the approval
  (04:30:46Z) and after `business_recovered` (04:31:18Z). Timeline (35 items) in
  `ai-6-server-records.json`: every lifecycle item has its `audit:<seq>` (1373–1420), the alerts read
  "fired" then "resolved (success on /orders/1001)".
- **`finish` ran after the TTL** (06:04Z, deadline 04:53:10Z). The approval and apply were inside
  the deadline; the apply saga's checks at 04:31Z are the recovery evidence. The `after_apply` probes
  in `ai-6.json` (`/health` 200, `/orders/1001` 200 at 06:04Z) were taken after the watchdog restore,
  so they show the restored lab, not the patched container. `finish`'s restore call was a no-op on
  the already restored experiment.
- v1's failed patch and verification are kept (patch `6d666362…`, verification `ba071119…`,
  manifest digest `sha256:25a8b428…`).


Owner observations during approval (recorded as found, not yet fixed):

1. The patch page lists the approval with a bare timestamp that is its **expiry** (`expires_at`,
   approval + 15 min = 09:42:07 UTC+8), not the decision time (09:27:07 UTC+8). The server record is
   correct; the console label is misleading.
2. The incident timeline has no approval or Lab-apply entries, and the incident stays
   `awaiting_approval` until the apply reaches `business_recovered` (by design: approval moves the
   patch, not the incident). The patch and Runner pages showed the progress; the incident page did not.
3. The console shows the patch digest truncated (16 hex digits on the page, 8 in the confirm dialog),
   and `GET /api/v1/patches/{id}` answers 401 to the browser's console session, so the owner cannot
   read the full digest before approving. The approval is bound server-side to the full digest of
   the shown patch, so this limits what the owner can check, not what gets applied.
4. In run 3 the LLM's hunk header said `@@ -73,7` while the changed line is 79 (run 4: `@@ -76,7`,
   correct); the console derived line 76 from that header. The diff applied because `git apply`
   locates the hunk by its context; the displayed line number comes from model output.

Count toward "GT-F001 ≥ 5 independent real closed loops": **5 PASS, 0 FAIL, 1 NOT_COMPLETED** (PASS: runs 3, 4, 5, 6, 8; NOT_COMPLETED: run 7, approval timeout, not a closed loop). Runs 3–5 carry the incident-state finding below (workflow resolution valid, incident `state` resolved during the fault); runs 6 and 8 are the PASS runs without it. Whether 3–5 count is the owner's call.

**Owner decision 2026-11-23 — strict closed-loop acceptance: 2/5** (runs 6 and 8). Runs 3–5 recovered the business but the incident `state` was resolved early by `/health`; they stay recorded as PASS under the earlier criteria and do not count toward the strict 5/5. Three more strict runs are needed (task A). From run 9 on, `driver.py finish` writes a machine-checked `strict.verdict` (owner's 8 criteria; branch `feat/console-approval-clarity`, spec requirement 12).

Observations 1–4 are addressed on branch `feat/console-approval-clarity` (`b1f608e`, CI PASS),
deployed to the lab host before run 5: full digest with copy on the patch page, in the approve
confirmation and on each approval row; decision time, expiry and consumption labelled separately;
approval and Lab apply steps on the incident timeline from `audit_events`; candidate patches stored
as the diff git renders after applying them (real hunk headers; submitted digest and corrected hunks
kept in provenance). Runs 3 and 4 above ran before that deploy; their stored patches are unchanged.

Owner observations during run 5 (new console):

5. The timeline items carry `ref: audit:<seq>` in the API, but the console does not display it.
6. The table diff view hides git's header lines (the `index` line), so the stored text and the
   rendered table differ in those lines; the digest is of the stored text, shown in full.
7. Timeline titles of some items use the object's current state at its creation time: the patch
   item at 10:07:45 read "Patch v1 applied_to_lab", and the 10:06:51 alert read "(resolved)".
8. "Diagnosis rev 1: partial" is the rule-based assessment (R10 support `medium`, customer impact
   through the agent not observed in the same trace), not the LLM/rule agreement; the console does
   not say so.

Observations 5–8 are addressed on `feat/console-approval-clarity` (`5762004`, CI PASS), deployed
before run 6: timeline lifecycle items come only from `audit_events` and show the state recorded at
the time, with `audit:<seq>` displayed; the LLM fusion writes `diagnosis.llm_fused`; alerts show
"fired" and "resolved" at their recorded times; the patch diff has a raw view of the stored text;
the diagnosis view separates rule evidence from LLM agreement. Run 5's signed evidence (`ai-5.json`,
attestations, audit rows 1313–1349) is unchanged; its timeline now reads "Patch v1 proposed" at
02:07:45. Run 5 predates `diagnosis.llm_fused`, so it has no fusion item.

## Finding after run 5: incident `state` resolved during the live fault (runs 3–5)

The owner noticed run 5's R10 alert ending at 02:07:09 while `/orders/1001` still failed. Cause
(read from the alert rows on the lab host): every R10 alert of runs 3, 4 and 5 was resolved by a
`/health` 200 of the same Order API instance (`recovery_route: "/health"`), about 18 s after firing.
`process_recoveries` documented "same route" but only checked the instance and `status < 500`. With
all alerts resolved, the vendored recovery gate set the incident `state` to `resolved`:

| Run | incident `resolved_at` (wrong) | approval | apply `business_recovered` | workflow `resolved` |
|---|---|---|---|---|
| 3 | 01:20:21Z | 01:27:07Z | 01:27:47Z | 01:27:56Z |
| 4 | 01:34:47Z | 01:39:48Z | 01:40:27Z | 01:40:30Z |
| 5 | 02:08:15Z | 02:11:38Z | 02:12:20Z | 02:12:28Z |

What still holds: each workflow `resolved` came only after the patch was `applied_to_lab`, which
requires the attested Lab apply acceptance (the runner replays the original failing request
`GET /orders/1001` against the deployed patch and gets 200, plus health and the verification tests).
What does not hold: the incident `state`/`resolved_at` of runs 3–5 claimed a recovery before the fix,
and a run whose workflow had still been `detected` would have been closed as "recovered on its own".
These records are kept as they are. Whether runs 3–5 count toward the five closed loops is the
owner's call; this file does not change their PASS label.

Fixed on `feat/console-approval-clarity` (`fb2fdb0`, then `f8027e7`, spec requirement 9): an alert
resolves only on a 2xx/3xx server span of the operation that failed (its route or MCP tool), from the
same service, after it started; the instance may differ, because Lab apply deploys the fix as a new
container (`fb2fdb0` required the same instance and would never have recovered after an apply; found
on run 5's rows before run 6). The timeline names the recovering operation. Confirmed live in run 6.

## Finding from run 7: approval accepted after the experiment was restored

Owner's account (15:31–15:33 UTC+8) and the records agree: the patch and incident pages showed no
expiry, the approve button was enabled, the approval was recorded (audit 1473) ten minutes after the
watchdog restore; only apply-to-lab compared the lab HEAD with the approved baseline, refused, and
revoked the approval (audit 1474), leaving the patch `approved_for_lab`. The server boundary held (no
patch reached a restored lab); the approval step and the console did not show or enforce the
baseline. Addressed on `feat/console-approval-clarity` as spec requirement 11 (approval refused when
the lab HEAD is not the baseline; the apply-time revoke returns the patch to `proposed`; experiment
state, deadline and a disabled approve/apply on the patch and incident pages). Run 7's records are
kept as they are; a new run (run 8) is needed for the fifth closed loop.

## Run 8 notes (timing the owner asked about)

- **Alerts close a few seconds before the apply stages are audited** (run 8: 08:03:12Z vs 08:03:17Z;
  run 6: 04:31:12Z vs 04:31:18Z). The runner executes deploy → health → business replays inside one
  job (08:02:54–08:03:17Z) and reports all stages in one signed result when the job ends; the audit
  rows carry the report time. The alert closes when the business replay's own server span from the
  new container (first seen 08:03:07Z) is ingested, i.e. during the job. Same event, two clocks: the
  span's time and the report time — not recovery before deployment.
- **business_recovered → resolved takes ~60 s now, 8 s in run 5.** The vendored LayerTrace recovery
  gate requires every alert resolved for `incident_recovery_stable_seconds = 60` (config default).
  Run 8: last alert end 08:03:12.19Z + 60 s = 08:04:12.19Z → resolved 08:04:14.00Z (next sweep). Run 6:
  04:31:12.89Z + 60 s → 04:32:19.39Z. Run 5's 8 s came from the alert-recovery bug: its alerts had been
  closed by `/health` at 02:07:09Z, so the window had long passed when the apply finished. ~60 s is the
  intended behaviour.
- The patch page shows the deadline in the viewer's time zone with the zone named
  (e.g. `Asia/Shanghai`), like every other time in the console.
- Commit `c18588a` added the two run 8 files without this summary (a failed edit script); this commit
  adds the summary.

## Strict re-check of runs 3–8 (driver `strict-check`, `0e34a20`, owner's 8 criteria)

`ai-N-strict.json` (one per run) were written by `driver.py strict-check` from each run's evidence
file (unchanged; sha256 compared before and after) and the live API, 2026-11-23 ~08:40Z.

| Run | Verdict | Failed checks |
|---|---|---|
| 3, 4, 5 | STRICT_FAIL | 2 (alerts closed ~18 s after firing, incident `resolved_at` before the apply), 7 (closed by `/health`), 8 (resolved before `business_recovered`) |
| 6 | STRICT_FAIL | 6 only: the runner's business replays on the patched container are 3×200 and signed, but the driver's own probe (06:04:48Z) came after the TTL restore (04:53:10Z), because `finish` ran late |
| 7 | STRICT_FAIL | no apply (2, 5, 6, 7, 8); restore not in its evidence (`finish` never ran; the watchdog restore itself was verified and attested) |
| 8 | **STRICT_PASS** | — |

Found while validating: run 7's three alerts, still firing after its timeout, were closed at
08:03:12Z by run 8's patched container (same service and route; the rule allows another instance)
and run 7's incident `state` became `resolved` 08:04:14Z while its workflow stays
`awaiting_approval`. The run 7 row above describes the state when it was recorded. Check 7 now
requires the closure to come after that run's own apply.

By the checker, run 6 misses criterion 6 as worded (the agent's own probe of the fixed endpoint). The
owner counted run 6 as strict; this is recorded for the owner to confirm.

## Task A — strict closed loops (owner's 8 criteria, verdict written by `finish`)

| File | Result | Strict | What happened |
|---|---|---|---|
| `ai-9.json` | **PASS** | **STRICT_PASS** (all 10 checks) | Driver `0e34a20`. GT-F001 injected 08:28:50Z (faulty commit `a9cb3d3`, attested; deadline 08:58:51Z) → probes: 1 `ConnectError` while the container restarted, then 2× HTTP 500 → incident R10 (`aa906ca9`), 2 alerts on `order-api@2b3ee609d0d0` → diagnosis rules + LLM (`partial`, `agrees_with_rules`) → reproduction real 3/3 `KeyError` → LLM patch v1 right first time (line 79, digest `sha256:749bb4c2…bed91`) → real verification PASSED (attested) 1/0, 2/0, 5/0 → `awaiting_approval` → owner checked the Runner page (no restore since 08:28Z) and the deadline line, approved v1 08:34:47Z (audit 1566), Lab apply requested 08:34:58Z → patched container `order-api@cd3517c9c72d` first seen 08:35:12Z; both alerts resolved 08:35:15Z by `/orders/1001` from it → apply `business_recovered` (attested; audit 1575–1578 at 08:35:20Z; runner replays 3×200) → incident `resolved` 08:36:15.18Z (audit 1579), 60.10 s after the last alert closed → `finish` 08:38:05Z: driver probe `/orders/1001` 200 at 08:38:05.74Z, restore requested 08:38:07.67Z → restored, `restore_verified`, attested. |
| `ai-10.json` | **PASS** | **STRICT_PASS** (all 10 checks) | GT-F001 injected 09:00:23Z (faulty commit `da97b28`, attested; deadline 09:30:23Z) → probes: 1 `ConnectError`, then 2× HTTP 500 → incident R10 (`10603918`), 2 alerts → diagnosis rules + LLM (`partial`, `agrees_with_rules`) → reproduction real 3/3 `KeyError` → **LLM patch v1 renamed the public field again** (`"tracking_status": row["tracking_status"]`, digest `sha256:f75e4b62…` = run 6's v1 text) → **real verification FAILED** (attested): after 1/1, regression 4/1 → v1 `superseded` → **v2 generated with v1's failure as feedback** (`verification_feedback: [v1 FAILED, 45790a67…]`; model hunk header `@@ -77` stored as git's `@@ -76`, `corrected_hunks: [77 → 76]`) → real verification PASSED (attested) 1/0, 2/0, 5/0 → owner approved v2 09:07:29Z (audit 1632), apply requested 09:07:37Z → both alerts resolved 09:07:54Z by `/orders/1001` from the patched container → apply `business_recovered` (attested; audit 1641–1644 at 09:08:00Z) → incident `resolved` 09:08:55.96Z (audit 1645), 61.4 s after the last alert closed → `finish` 09:24:42Z: driver probe 200 at 09:24:42.45Z, restore requested 09:24:44.04Z → restored, `restore_verified`, attested. |
| `ai-11.json` | **PASS** | **STRICT_PASS** (all 10 checks) | GT-F001 injected 09:29:13Z (faulty commit `635a762`, attested; deadline 09:59:13Z) → 3 probes HTTP 500 → incident R10 (`ad8c6ee9`), 3 R10 alerts → diagnosis rules + LLM (`partial`, `agrees_with_rules`) → reproduction real 3/3 `KeyError` → LLM patch v1 right first time (model hunk header `@@ -74` stored as git's `@@ -76`, `corrected_hunks: [74 → 76]`; digest `sha256:749bb4c2…bed91`) → real verification PASSED (attested) 1/0, 2/0, 5/0 → owner approved v1 09:33:49Z (audit 1688), apply requested 09:33:57Z (1690), committed/dispatched 09:33:58Z (1691/1693) → all 3 alerts resolved 09:34:15.03Z by `/orders/1001` from the patched container → deployed / health_verified / `business_recovered` / applied 09:34:20Z (1697–1700, attested; runner replays 3×200) → incident `resolved` 09:35:18.53Z (1701), 63.5 s after the alerts closed → `finish` 09:37:02Z: driver probe 200 at 09:37:02.88Z, restore requested 09:37:04.65Z → restored, `restore_verified`, attested. |

Strict count (task A complete): by the checker **4/5** — runs 8, 9, 10, 11 STRICT_PASS; by the owner's
count **5/5** — runs 6, 8, 9, 10, 11 (run 6 misses only check 6, the agent's own post-fix probe, which ran
after the TTL restore; its business recovery is proven by the runner's signed replays). Task A's three
new runs (9, 10, 11) are all STRICT_PASS.

Recurring timing, same in runs 6, 8 and 9 (not anomalies):

- Alerts close ~5 s before the apply stages are audited: the alert closes when the runner's business
  replay span from the new container is ingested (run 9: 08:35:15Z); the runner reports all stages in
  one signed result at the end of its job, and the audit rows carry that report time (08:35:20Z).
- The incident resolves exactly `incident_recovery_stable_seconds = 60` after the last alert closed
  (run 9: 08:35:15.08Z → 08:36:15.18Z = 60.10 s; run 8: 61.8 s; run 6: 66.5 s), plus up to one
  sweep interval. Measured from `business_recovered` it looks like ~55 s only because the alert closed
  ~5 s before that stage was reported. It is the stable window, not a once-a-minute poll.

Owner's two questions during run 10, answered from the lab database:

- Restore jobs: the owner read `lab.restore_fault` entries at 16:22:24, 16:27:43, 16:31:34 and 16:34:40
  (UTC+8). No job of any kind was created within ±10 s of those times. Today's `lab.restore_fault`
  jobs (UTC+8): 09:29, 09:42, 10:19, 12:53 (watchdog, run 6), 15:22 (watchdog, run 7), 16:05:32 (run 8
  finish), 16:38:08 (run 9 finish), 17:24:44 (run 10 finish). Runner jobs 16:20–16:40: inject 16:28:52,
  repro 16:29:34, verify 16:29:59, apply 16:34:59, restore 16:38:08 — none between run 9's injection and
  its apply. Run 9's strict check 5/6 read the experiment history itself (restore requested 08:38:07Z,
  after the apply and the driver probe).
- `patch.applied_to_lab` actor: audit 1644 (run 10) is `ghosttrace:runner`, as in runs 6, 8, 9
  (1419, 1521, 1578); the timeline API returns `source: ghosttrace:runner` for it. The adjacent
  `patch.apply requested` (audit 1634) is `approver`.

Owner's run 11 observations, answered from the API and audit log:

- Restore jobs: the owner re-read the Runner page (5 restores: 17:24:44, 16:38:08, 16:05:32, 15:22:17,
  12:53:11 UTC+8) and withdrew the run 10 query; matches the database list above.
- "Missing apply stages": all present — committed 1691, dispatched 1693, deployed 1697, health_verified
  1698, `business_recovered` 1699, applied 1700 (`ghosttrace:runner`), resolved 1701; the approval is audit
  1688 "Patch v1 approved by approver" (source `approver`), apply requested 1690. The owner's reading mapped
  the numbers 1698–1701 to other entries.
- "R10, R11, R12": the three closed alerts are all R10 (starts 09:29:19/20/21Z, all ended 09:34:15.03Z,
  `recovery_route /orders/1001`).

## GT-F002 (task B) — mcp run 1: NOT_COMPLETED

Files: `mcp-1.json` / `mcp-1.log` (driver up to AWAITING_APPROVAL, unchanged), `mcp-1-outcome.json`
(the rest, read from the server records afterwards).

| Step | Result |
|---|---|
| Inject 8101 → 8199 (signed, faulty commit 5206246) | ok, 09:53:40Z |
| Agent chats | 3/3 failed, connection refused |
| R11 alert → incident 3e9cfc17 open | ok |
| Diagnosis | R11 `supported`, `deploy/lab.env:2`, LLM agrees with the rules |
| Reproduction / verification | 3/3 real; PASSED real, attested (before 1/0, after 1/0, regression 5/0) |
| Owner approved / applied | 09:59:12Z / 09:59:20Z (audit 1745/1747), before the 10:23:40Z deadline |
| Apply saga | `business_recovered` 09:59:44Z (audit 1756); 3× `track_shipping` 200 on order-mcp |
| Alerts | 3 of 4 R11 (+5 R3 children) closed 09:59:43Z by `tool:track_shipping`; **R11 `get_order` (09:53:50Z) never closed** |
| Incident resolved | **no** — still open |
| `finish` (agent chat before restore, strict verdict) | **not run** before the TTL |
| Restore | watchdog, TTL expired, 10:23:59Z (audit 1766), attested |

Why it isn't a pass, both causes recorded:

1. The operator agent did not run `finish` between the apply and the TTL. A chat now would hit the
   restored lab (port 8101 from the restore commit) and succeed regardless of the patch, so it was not run.
2. Even with `finish` in time, the incident would most likely not have resolved: the third fault chat
   called `get_order`, and R9 recovery needs a success on the same operation. The runner's
   business-recovery replay only exercises `mcp:track_shipping`, and the shipping question normally
   makes the agent call `track_shipping` only. This is a gap in the GT-F002 recovery path, not a timing issue.

Side effects: this run's `track_shipping` successes closed the older GT-F002 incidents (11-12 and the two
11-22 rehearsals), which resolved at 10:00:53Z after the 60 s window — the gate works when every alert's
operation recovers.

Separate gap: the support-agent R3 incident (50ff3912…, open since 11-12) can never recover — support-agent
server spans are `/chat` with no tool name, so nothing matches `tool:<name>`. It did not block 3e9cfc17.
