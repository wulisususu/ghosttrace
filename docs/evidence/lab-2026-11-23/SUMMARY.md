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

Count toward "GT-F001 ≥ 5 independent real closed loops": **2 PASS, 0 FAIL** so far (runs 3, 4).

Observations 1–4 are addressed on branch `feat/console-approval-clarity` (`b1f608e`, CI PASS),
deployed to the lab host before run 5: full digest with copy on the patch page, in the approve
confirmation and on each approval row; decision time, expiry and consumption labelled separately;
approval and Lab apply steps on the incident timeline from `audit_events`; candidate patches stored
as the diff git renders after applying them (real hunk headers; submitted digest and corrected hunks
kept in provenance). Runs 3 and 4 above ran before that deploy; their stored patches are unchanged.
