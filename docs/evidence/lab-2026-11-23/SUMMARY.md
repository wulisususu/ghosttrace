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

Count toward "GT-F001 ≥ 5 independent real closed loops": **3 PASS, 0 FAIL** so far (runs 3, 4, 5).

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

Fixed on `feat/console-approval-clarity` (`fb2fdb0`, spec requirement 9): an alert resolves only on a
2xx/3xx of the operation that failed (its route or MCP tool), on the same instance, after it started;
the timeline names the recovering operation.
