# Commit ids after the 2026-11-26 history rewrite

On 2026-11-26 the owner force-pushed `main` on GitHub (`3025712` → `e8a1d29`). All 189 commits were rewritten to the
author and committer `Kiro IDE <kiro-ide@ghosttrace.invalid>`. For every commit the tree, the author and committer
dates and the full message are unchanged; the pairs below were checked tree by tree. The same rule as the 2026-11-25
rewrite applies (`docs/evidence/lab-2026-11-25/SUMMARY.md`): documents and evidence keep the ids that were current
when they were written. The lab-host checkout, deploy records and CI runs up to 2026-11-26 name the old ids. Use this
table to find each one on `main`.

Generated with `git rev-list --reverse` on both histories, paired in order, trees compared.

## Ids that matter most

| Old | New | Meaning |
|---|---|---|
| `20fd6f1` | `85aa9c8` | first lab deployment |
| `8bd5777` | `a9fe7dc` | feature code of the release |
| `336aff8` | `3bf1f5a` | deployed release version on the lab host |
| `3025712` | `e8a1d29` | `main` before the rewrite |

The ids in the 2026-11-25 table (`docs/evidence/lab-2026-11-25/SUMMARY.md`, column "New") are old ids of this
rewrite and are listed below too. `e0605a4`, deployed on 2026-11-25, is `26b374f` there and `89b1e62` now.

## All commits (oldest first)

| # | Old | New | Author date (UTC) | Subject |
|---|---|---|---|---|
| 1 | `94c8659` | `7e8e267` | 2026-11-07 20:58 | vendor: import LayerTrace sources verbatim from chennaji9/LayerTrace@2c50073 |
| 2 | `8ab44dd` | `011fcc3` | 2026-11-07 21:01 | vendor: import remaining LayerTrace modules verbatim (2c50073) |
| 3 | `5fbc864` | `b6ba863` | 2026-11-07 21:07 | vendor: adapt LayerTrace imports, headers and shims |
| 4 | `7df3821` | `64b8b09` | 2026-11-07 21:07 | build: uv workspace, settings and portable database models |
| 5 | `9119564` | `2cfb530` | 2026-11-07 21:12 | M0: engineering base, migrations, ADRs, compliance files |
| 6 | `51b8709` | `a04f621` | 2026-11-07 21:25 | M1: AI Customer Support Agent lab target |
| 7 | `7692628` | `1ec8fc6` | 2026-11-07 21:42 | M2: telemetry ingestion, API core, incident detection core |
| 8 | `40c47d0` | `5087da1` | 2026-11-07 21:57 | M3: LayerTrace integration and rules diagnosis core |
| 9 | `d32121c` | `3f1def3` | 2026-11-07 21:58 | vendor: import AI Aegis SDK shared core verbatim (Goodevenin9/ai-aegis@f95d5b8) |
| 10 | `c315699` | `7ac96fd` | 2026-11-07 21:58 | vendor: add provenance header to AI Aegis SDK core |
| 11 | `4a290fd` | `e50c518` | 2026-11-07 22:04 | M4: AI Aegis security integration |
| 12 | `4b1f696` | `d4349bf` | 2026-11-07 22:06 | M5-M6: incident severity management, GT-F003 503 fault, per-rule diagnoses |
| 13 | `27dacf7` | `132572a` | 2026-11-07 22:10 | M7: LLM-assisted root cause analysis with deterministic validation |
| 14 | `5a8a426` | `aea9555` | 2026-11-07 22:20 | M8-M9: fault reproduction and patch generation |
| 15 | `0ac2449` | `13844c2` | 2026-11-08 00:54 | M10-M11: verification engine and remote lab runner |
| 16 | `48a0d07` | `1197e74` | 2026-11-08 00:59 | M12: approval service, apply-to-lab and Fault Lab experiments |
| 17 | `2257069` | `d116ca7` | 2026-11-08 01:25 | M13: English web console, overview API and CLI |
| 18 | `4cb6355` | `b070e7e` | 2026-11-08 01:50 | M14: deploy files, retention, security scans, docs and delivery report |
| 19 | `e0ceaa4` | `14dbc37` | 2026-11-08 04:24 | vendor: import inventory/unresolved.py and inventory/probe_service.py verbatim (LayerTrace@2c50073) |
| 20 | `41a4efb` | `85cb251` | 2026-11-08 04:24 | vendor: adapt imports and headers of inventory/unresolved.py and probe_service.py |
| 21 | `b8b3095` | `c9685b3` | 2026-11-08 05:54 | M14+: lab-host probe API, task interruption, identity confirmation, OCSF export |
| 22 | `91f56bb` | `cfa229c` | 2026-11-08 10:33 | Console redesign: "Lab Report" design system, bilingual EN/中文 |
| 23 | `7fddf93` | `2ebc3c6` | 2026-11-08 12:28 | Console: implement the full "Lab Report" page designs |
| 24 | `2e144bf` | `1285983` | 2026-11-08 14:48 | Fix sandbox mount policy: normalised deny list + allow-listed test dirs |
| 25 | `4b3898c` | `73230df` | 2026-11-08 15:16 | docs: record remote CI PASS for the sandbox mount policy fix |
| 26 | `56c5615` | `5259c73` | 2026-11-08 15:43 | Verification verdict fails closed on missing evidence (P0) |
| 27 | `a73e974` | `0b67c70` | 2026-11-08 15:57 | Bind sessions to one credential; refuse duplicate token actor ids (P1) |
| 28 | `2a65ff2` | `d274388` | 2026-11-08 16:21 | Review batch: lab DB tmpfs + readiness, checked Docker steps, replay fidelity, scoped diffs, cleanup, body limit |
| 29 | `ec39b8a` | `ffad52a` | 2026-11-08 18:01 | Unify source-scope authorization; no prefix matching (P1-02) |
| 30 | `35b2d28` | `e78916f` | 2026-11-08 18:01 | Patch rejection revokes active approvals; apply-to-lab re-checks locked patch state |
| 31 | `115f810` | `4a82508` | 2026-11-09 02:33 | Lab apply saga, staged lab acceptance, attested runner results (P1-03, P1-04, P1-05) |
| 32 | `a19911b` | `3cc5c87` | 2026-11-09 06:10 | Sandbox RLIMIT_NPROC fallback; pin base images by digest (RL-09) |
| 33 | `20fd6f1` | `85aa9c8` | 2026-11-09 07:54 | Support agent: resolve the default tool policy lazily (crashed at import in lab images) |
| 34 | `d394a6b` | `e462c42` | 2026-11-09 08:02 | Record the first real lab deployment (EC2); runner unit ProtectHome=read-only (RL-11) |
| 35 | `84a136d` | `810393b` | 2026-11-09 08:32 | Runner: job scratch in --workdir, not /tmp (PrivateTmp hid bind sources from the daemon) |
| 36 | `b6667bc` | `a9b22c6` | 2026-11-09 08:38 | Escape suite: judge host-secret reachability correctly (failed on the first real run) |
| 37 | `a1a4cd7` | `1745a87` | 2026-11-09 08:47 | Resolve the incident workflow when the recovery gate passed before the apply reported |
| 38 | `ad555b9` | `9a6a5f9` | 2026-11-09 08:50 | Record the first real GT-F001 loop and RL-08 on the EC2 lab host |
| 39 | `41fa34d` | `63c3225` | 2026-11-09 09:06 | Lab stack: agent task-event spool on /tmp (read-only root crashed /chat) |
| 40 | `f017e09` | `98901c8` | 2026-11-09 09:16 | Order MCP: admit the configured mcp_url Host under DNS-rebinding protection |
| 41 | `8f0b508` | `d8b109a` | 2026-11-09 09:16 | Ingestion: never move resource last_seen backwards on out-of-order OTLP batches |
| 42 | `44f4681` | `bcf9f71` | 2026-11-09 09:32 | Lab stack: mount the GT-F004 sentinel volume on order-mcp, which writes it |
| 43 | `bd31faa` | `95b9407` | 2026-11-09 09:38 | Record RL-03, GT-F004 and RL-10 on the EC2 lab host with a real model |
| 44 | `d726807` | `b08cba5` | 2026-11-09 10:06 | Web: drop the 'Built on LayerTrace and AI Aegis' line from the login page |
| 45 | `b0bde3d` | `3625142` | 2026-11-09 12:37 | LLM repair: room for reasoning models, and feed failed real verifications back into patch regeneration |
| 46 | `bad2514` | `22ac3c5` | 2026-11-09 12:45 | Record the first AI repair run with a real model (RL-15) |
| 47 | `6cf6346` | `e83dd8f` | 2026-11-09 14:01 | Fault Lab: inject and restore as a recoverable saga (ADR-0016) |
| 48 | `2aa2a83` | `e655bd1` | 2026-11-09 14:10 | Record the Fault Lab saga run on the EC2 lab host |
| 49 | `9fe41b5` | `111c7d1` | 2026-11-09 14:49 | Docs: align README, limitations and the Kiro spec with the lab-host results |
| 50 | `bb30bf6` | `57c7576` | 2026-11-12 06:55 | docs: unify the early usage entries as Kiro IDE sessions |
| 51 | `c8f89b6` | `76a26d1` | 2026-11-12 07:16 | docs: align all records with Kiro IDE attribution |
| 52 | `3117e2e` | `9a298e9` | 2026-11-12 08:07 | Kiro hooks: block agent edits of _vendor/, ruff on save, status-docs reminder |
| 53 | `4b67226` | `ceeba31` | 2026-11-12 08:14 | Spec: lab reliability experiments (GT-F002/F003, verified restores, rollback drill) |
| 54 | `cdc74d4` | `c3896c4` | 2026-11-12 08:37 | Lab: verified inject/restore checks, rollback drill patch, lab drivers (lab-reliability tasks 1-3) |
| 55 | `93f9562` | `22fd360` | 2026-11-12 09:22 | Record GT-F002/F003 3/3 and the checked TTL restore on the lab host (lab-reliability tasks 5.1, 5.2) |
| 56 | `e25c2cc` | `ff95458` | 2026-11-12 10:14 | Fault Lab restore: accept a later commit whose tree equals the fault (rollback of a failed apply) |
| 57 | `d7d3c13` | `5aab9ac` | 2026-11-12 10:22 | Record RL-13 failure path PASS on the lab host (owner-approved rollback drill) |
| 58 | `e8c736a` | `493313f` | 2026-11-12 10:25 | Docs: RL summary lines in the spec and architecture match remote-lab-pending (RL-07, RL-13 PASS) |
| 59 | `77dd940` | `9aef90e` | 2026-11-13 01:25 | Record RL-15 run 1 FAIL (approval after the TTL) and the LLM diagnosis running out of tokens |
| 60 | `d8f2d11` | `380ca63` | 2026-11-13 01:40 | Limitations: RL-15 run 2's first AI patch verified directly (3 of 4 first attempts failed) |
| 61 | `1f6a566` | `23916ac` | 2026-11-13 01:47 | Runner: force-recreate lab services on rebuild |
| 62 | `823ca1c` | `e59927f` | 2026-11-13 02:01 | Runner claim: expire stale leases before the concurrency check |
| 63 | `fe8d109` | `58946f5` | 2026-11-13 02:07 | Record RL-15 run 2: AI-generated patch approved and applied, business recovered, incident resolved |
| 64 | `35e9a3d` | `adfb637` | 2026-11-13 02:12 | Docs: sync spec headers with remote-lab-pending (2026-11-13, RL-15 run 2) |
| 65 | `49e9af6` | `ce5298d` | 2026-11-20 08:57 | test(rca): 1 bug-condition exploration tests for llm-rca-empty-output-fix (strict xfail) |
| 66 | `c05cdee` | `7b3febe` | 2026-11-20 08:58 | spec(llm-rca): owner additions - hard daily token/request caps (2.11, task 3.10); task 1 done |
| 67 | `5929d63` | `1252f77` | 2026-11-20 09:01 | test(rca): 2 preservation properties (frozen request-body oracle, parse, untrusted blocks) |
| 68 | `1b204dd` | `b2d2961` | 2026-11-20 09:04 | fix(rca): 3.1 record reasoning token count and presence, never the reasoning text |
| 69 | `8efbd0c` | `36f791c` | 2026-11-20 09:05 | fix(rca): 3.2 classify RCA attempt outcomes; split invalid JSON from schema errors |
| 70 | `04c5310` | `51aa55e` | 2026-11-20 09:08 | fix(rca): 3.3 machine-readable unavailable reasons; LLMTimeout when every attempt timed out |
| 71 | `c6ab42f` | `712e02c` | 2026-11-20 09:15 | fix(rca): 3.4 bounded RCA attempt loop with compact retry context |
| 72 | `84f5beb` | `dd45289` | 2026-11-20 09:17 | fix(llm): 3.10 hard daily token and request caps independent of unit prices |
| 73 | `3fcf8a7` | `5daab41` | 2026-11-20 09:22 | fix(rca): 3.5 rca-v2 prompt, whole-section trimming, nested-delimiter fix |
| 74 | `07705c1` | `29fc4ac` | 2026-11-20 09:25 | feat(llm): 3.6 opt-in RCA reasoning control via build_request_body (default off) |
| 75 | `89d97a0` | `f7e8971` | 2026-11-20 09:26 | feat(web): 3.7 labels for the RCA model outcome classes (en/zh) |
| 76 | `8c184ba` | `cd644c9` | 2026-11-20 09:28 | test(rca): use an allow-listed fake token in the redaction property; spec tasks 3.x done |
| 77 | `c613f66` | `eea9765` | 2026-11-20 09:35 | lab(driver): rca-trial action for llm-rca-empty-output-fix tasks 5.2/5.3 |
| 78 | `1aa5803` | `a8178a2` | 2026-11-20 09:36 | spec(llm-rca): task 4 PASS (CI 44710971577), 5.1 deployed to the lab host |
| 79 | `1a85196` | `72d2be8` | 2026-11-20 10:08 | Record P0-01 real-model RCA trials: LLM diagnosis 4/5 PASS (RL-15 stays PARTIAL) |
| 80 | `7466a0c` | `9af80be` | 2026-11-20 18:39 | fix(rca): map container paths in LLM hypotheses to repository paths (RL-15 trial 4) |
| 81 | `3abb8f7` | `ff49eac` | 2026-11-20 18:42 | spec(llm-rca): 5.5 container-path mapping done; 5.6 re-run NOT_RUN (needs authorisation) |
| 82 | `bc6fe90` | `c28590a` | 2026-11-20 18:53 | lab(driver): record validation notes (runtime-path mapping) in rca-trial evidence |
| 83 | `ba39e5d` | `cef40de` | 2026-11-20 18:53 | lab(driver): rca-v3 label for the post-mapping trial batch (separate evidence files) |
| 84 | `817cfe0` | `ae032d6` | 2026-11-20 19:02 | Record second real RCA batch after the path fix: 5/5 PASS (RL-15 stays PARTIAL) |
| 85 | `0a54abd` | `d9fc787` | 2026-11-21 21:53 | RCA: accept an LLM root cause only at the recorded point of failure (P0-2) |
| 86 | `779891b` | `106b248` | 2026-11-21 22:01 | Repair: a causally validated LLM diagnosis drives the patch (P0-1) |
| 87 | `b034753` | `be3654d` | 2026-11-22 03:54 | spec: record remote CI PASS for rca-causal-evidence and llm-diagnosis-driven-patch (task 5) |
| 88 | `f0a1388` | `0cac8dd` | 2026-11-22 04:07 | Jobs: stop cancelled or lost worker jobs and hand dead runner jobs to their hooks (P1) |
| 89 | `b5e902e` | `7cd5d33` | 2026-11-22 14:36 | spec(job-recovery-hardening): task 5 PASS (CI 45033443751) |
| 90 | `1a6012d` | `97d60ad` | 2026-11-22 15:20 | Console: guided demo — one incident through the main flow with honest step states (P1) |
| 91 | `c9c148a` | `24bff34` | 2026-11-22 15:50 | spec(guided-demo): task 6 PASS (CI 45040208178) |
| 92 | `d1226e8` | `eb66411` | 2026-11-22 16:49 | lab(driver): rca-v4 label (causal-evidence validator; FAIL if another location is accepted); record patch diagnosis basis |
| 93 | `1f7fee3` | `dac97c0` | 2026-11-22 17:13 | docs(runbook): single-VM lab host needs the compose override; never plain make up there |
| 94 | `e26b373` | `67f590c` | 2026-11-22 17:13 | Repair: MCP configuration faults — config location, tool-call replay, MCP sandbox, MCP lab acceptance (P2, WIP) |
| 95 | `ad77875` | `6927bee` | 2026-11-22 17:20 | lab(driver): idempotency keys unique per execution (a re-used run number hit an old key: 500 on 2026-11-22) |
| 96 | `47a9055` | `f48fad7` | 2026-11-22 17:17 | P2: integration tests for the MCP config repair chain; driver mcp-prepare (GT-F002 repair loop, stops before approval) |
| 97 | `50f03c2` | `df8ec8b` | 2026-11-22 17:25 | API: a reused idempotency key for a different job is 409, not 500 (found on the lab host) |
| 98 | `a1a3867` | `81c0a53` | 2026-11-22 17:30 | Record P0 lab runs 2026-11-22: causal-evidence RCA 5/5 (0 wrong root causes), LLM-basis patch verified up to approval |
| 99 | `ec53e80` | `89d886d` | 2026-11-22 17:34 | Verification: an MCP tool-call replay succeeds on exit 0 + same route + no error class (found on the lab host) |
| 100 | `9859f3e` | `db10c51` | 2026-11-22 17:38 | Record P2 lab runs 2026-11-22: GT-F002 MCP config repair verified real up to approval (run 1 FAIL kept) |
| 101 | `fea9a58` | `014c400` | 2026-11-22 17:52 | spec(mcp-config-repair): task 6 PASS (CI 45051576498) |
| 102 | `c73c8bb` | `9791674` | 2026-11-23 01:31 | Lab 2026-11-23: GT-F001 run 3 real closed loop with owner approval and Lab apply — PASS (RL-15 task 6) |
| 103 | `9db94c0` | `8b820c2` | 2026-11-23 01:42 | Lab 2026-11-23: GT-F001 run 4 real closed loop with owner approval — PASS (2/5) |
| 104 | `b1f608e` | `3f0a88d` | 2026-11-23 01:52 | Console approval clarity: full digest with copy, labelled approval times, audit-backed timeline, canonical diffs |
| 105 | `34ab1ff` | `3208882` | 2026-11-23 02:00 | spec(console-approval-clarity): tasks 4-5 PASS (CI 45097067239, deployed b1f608e) |
| 106 | `fe06541` | `36177d2` | 2026-11-23 02:00 | Lab 2026-11-23 summary: console observations addressed on feat/console-approval-clarity before run 5 |
| 107 | `7f2307a` | `81eace9` | 2026-11-23 02:20 | Lab 2026-11-23: GT-F001 run 5 real closed loop on the new console, full digest checked by the owner — PASS (3/5) |
| 108 | `5762004` | `1d025be` | 2026-11-23 02:28 | Timeline from the audit log at event time, audit refs, raw diff view, rule evidence vs LLM agreement |
| 109 | `ac4ab93` | `783fd3f` | 2026-11-23 02:34 | spec(console-approval-clarity): tasks 8-9 PASS (CI 45100369204, deployed 5762004) |
| 110 | `c34f99b` | `cbfe2d0` | 2026-11-23 02:34 | Lab 2026-11-23 summary: observations 5-8 addressed before run 6; run 5 evidence unchanged |
| 111 | `fb2fdb0` | `f5063bc` | 2026-11-23 03:34 | Alerts recover only on a business success of the operation that failed, not on a health check |
| 112 | `3321fb6` | `0906c2b` | 2026-11-23 03:34 | Lab 2026-11-23: finding — runs 3-5 incident state resolved during the live fault (/health closed R10 alerts); records kept |
| 113 | `b08af2a` | `a6e6600` | 2026-11-23 03:39 | spec(console-approval-clarity): task 11 PASS (CI 45106780325), deployed fb2fdb0; live check pending run 6 |
| 114 | `f8027e7` | `b87ee6e` | 2026-11-23 03:42 | Alert recovery: same service and operation, any instance (the fix is deployed as a new container) |
| 115 | `b2e89b5` | `c277214` | 2026-11-23 03:48 | spec(console-approval-clarity): revision f8027e7 CI 45107609114, deployed; live check pending run 6 |
| 116 | `d750ea1` | `5257a21` | 2026-11-23 06:07 | Lab 2026-11-23: GT-F001 run 6 — wrong AI patch v1 rejected by real verification, v2 from its failure, owner-approved — PASS (4/5) |
| 117 | `1e927f4` | `f8f57ea` | 2026-11-23 06:08 | spec(console-approval-clarity): task 12 PASS — run 6 alerts held through /health, resolved by /orders/1001 on the patched container |
| 118 | `65b2255` | `c3a67f4` | 2026-11-23 06:24 | Patch page: show the real failed verification a patch was written from, and which version read it |
| 119 | `4379f1a` | `9f6d446` | 2026-11-23 06:29 | spec(console-approval-clarity): task 14 PASS (CI 45123864509), deployed 65b2255; live page check pending owner |
| 120 | `7e7598b` | `2bf0bca` | 2026-11-23 06:30 | Showcase: the patch page now shows the v1 → v2 feedback chain (console 65b2255) |
| 121 | `a496093` | `e14531c` | 2026-11-23 06:48 | spec(console-approval-clarity): task 15 PASS — owner checked live pages; 375 px checked on real responses; header labels reported by the owner are not rendered by the console |
| 122 | `045a727` | `ffa6f43` | 2026-11-23 07:38 | Lab 2026-11-23: GT-F001 run 7 — NOT_COMPLETED (approval timeout); late approval refused at apply and revoked, nothing applied |
| 123 | `0cb670e` | `fa16cbe` | 2026-11-23 07:46 | Approval only while the lab still runs the patch's baseline; show the experiment state (run 7) |
| 124 | `0591491` | `3069dcd` | 2026-11-23 07:51 | spec(console-approval-clarity): task 18 PASS (CI 45133531157), deployed 0cb670e, checked on run 7's records |
| 125 | `c18588a` | `92b58db` | 2026-11-23 08:07 | Lab 2026-11-23: GT-F001 run 8 — PASS (5/5): owner-approved v1 inside the deadline, alerts held until /orders/1001, resolved after recovery |
| 126 | `64ca86f` | `ca43eb9` | 2026-11-23 08:08 | Lab 2026-11-23 summary: run 8 row, count 5 PASS / 1 NOT_COMPLETED, timing notes (completes c18588a) |
| 127 | `2569dfa` | `83a0f79` | 2026-11-23 08:17 | Lab driver: strict closed-loop verdict for GT-F001 runs; incident API returns resolved_at |
| 128 | `9f9d74b` | `2dd4093` | 2026-11-23 08:17 | Lab 2026-11-23 summary: owner's strict closed-loop count 2/5 (runs 6, 8); task A needs three more |
| 129 | `0e34a20` | `f3a7ecf` | 2026-11-23 08:22 | Lab driver strict check 7: alerts must close after this run's apply (run 7's were closed by run 8's fix) |
| 130 | `445d7cd` | `eb1be7e` | 2026-11-23 08:26 | spec(console-approval-clarity): task 20 PASS — strict checker validated on runs 3–8's real records |
| 131 | `c49da2b` | `59d47b8` | 2026-11-23 08:26 | Lab 2026-11-23: strict re-check of runs 3–8 (8 STRICT_PASS; 6 misses only the agent's own post-fix probe; run 7 alerts later closed by run 8's fix) |
| 132 | `cdb446e` | `5734ca2` | 2026-11-23 08:38 | Lab 2026-11-23: GT-F001 run 9 — PASS, STRICT_PASS (all 10 checks); strict count 2 by checker / 3 by owner |
| 133 | `97b0122` | `84489e0` | 2026-11-23 09:26 | Lab 2026-11-23: GT-F001 run 10 — PASS, STRICT_PASS; wrong v1 rejected by real verification, v2 from its failure (second occurrence); owner's two questions answered from the DB |
| 134 | `836b2ea` | `404cdb9` | 2026-11-23 09:26 | Showcase run 10: exact audit times for v1/v2 and their verifications |
| 135 | `005dee5` | `77f73b1` | 2026-11-23 09:38 | Lab 2026-11-23: GT-F001 run 11 — PASS, STRICT_PASS; task A complete (strict 4/5 by checker, 5/5 by owner's count); run 11 observations answered from the API |
| 136 | `9baf143` | `48aa4d7` | 2026-11-23 09:42 | Lab driver, GT-F002: ask the agent before the restore; strict verdict for MCP runs |
| 137 | `734e4d9` | `e5227ad` | 2026-11-23 11:58 | Lab 2026-11-23: GT-F002 mcp run 1 — NOT_COMPLETED (owner applied in time; finish not run before TTL; get_order R11 alert never recovered) |
| 138 | `f3b6766` | `cd40b5f` | 2026-11-23 12:27 | mcp-recovery-evidence: prove every failed tool after an apply; tool-scoped R3 recovery; driver evidence before the TTL |
| 139 | `496fb27` | `980c9c4` | 2026-11-23 12:38 | spec(mcp-recovery-evidence): task 7 PASS (CI 45174539316), deployed f3b6766, lab target upgrade ad6b39e, live linked R3 recovery checked |
| 140 | `9a31f5f` | `5e0c145` | 2026-11-23 14:25 | evidence(gt-f002): run 2 NOT_COMPLETED — no apply before the deadline; lab restored; fault chat 1 unhandled 500 |
| 141 | `aeff326` | `d1744b5` | 2026-11-23 17:18 | lab readiness before 'running'; agent reports an unreachable MCP server as a structured failure; strict check 1b requires the injected fault's class |
| 142 | `6633356` | `5f0033d` | 2026-11-23 17:25 | spec(mcp-recovery-evidence): task 7a CI 45226373458, deployed aeff326, lab target upgrade a1fc725, read-only pre-flight |
| 143 | `f63823f` | `ccd4920` | 2026-11-24 01:26 | evidence(gt-f002): run 3 driver STRICT_PASS; audit finding: get_order child alerts closed with track_shipping parents |
| 144 | `8ee4c8f` | `9757be5` | 2026-11-24 01:48 | correlated alerts recover only on their own operation; strict check 7 covers every alert of the run |
| 145 | `080e75a` | `61eb19b` | 2026-11-24 01:54 | spec(mcp-recovery-evidence): task 7b CI 45307758169, deployed 8ee4c8f, read-only pre-flight for run 4 |
| 146 | `c06e04c` | `5e82a8e` | 2026-11-24 02:05 | evidence(gt-f002): run 4 STRICT_PASS; independent audit: all 12 alerts closed by their own tool after the apply |
| 147 | `edde508` | `94f92ab` | 2026-11-24 02:17 | incident workflow follows the recovery gate after a reopen; only the gate resolves a workflow |
| 148 | `64bd801` | `109e31f` | 2026-11-25 03:52 | spec(reopened-incident-workflow): tasks 5-6 done; CI 45325523684, deployed edde508, 95dffeea synced |
| 149 | `4d3d6d8` | `cbe3f65` | 2026-11-25 06:54 | Merge branch 'fix/llm-rca-empty-output' into integration/2026-11-24 |
| 150 | `d185a9e` | `254ca28` | 2026-11-25 06:54 | Merge branch 'feat/rca-causal-evidence' into integration/2026-11-24 |
| 151 | `4cde241` | `7b27bab` | 2026-11-25 06:54 | Merge branch 'feat/mcp-config-repair' into integration/2026-11-24 |
| 152 | `c591e4a` | `f4a731a` | 2026-11-25 06:54 | Merge branch 'feat/console-approval-clarity' into integration/2026-11-24 |
| 153 | `eb1f693` | `aa7fe5a` | 2026-11-25 06:54 | Merge branch 'feat/mcp-recovery-evidence' into integration/2026-11-24 |
| 154 | `bcea19c` | `bdf7b23` | 2026-11-25 06:54 | Merge branch 'fix/reopened-incident-workflow' into integration/2026-11-24 |
| 155 | `e81924f` | `100a30f` | 2026-11-25 06:55 | Merge branch 'feat/job-recovery-hardening' into integration/2026-11-24 |
| 156 | `742deb5` | `05ba009` | 2026-11-25 07:00 | Merge branch 'feat/guided-demo' into integration/2026-11-24 |
| 157 | `26b374f` | `89b1e62` | 2026-11-25 07:02 | Merge branch 'feat/llm-diagnosis-driven-patch' into integration/2026-11-24 |
| 158 | `c0bcb1c` | `aedd438` | 2026-11-25 08:01 | docs+evidence: integration smoke 2026-11-25 on e0605a4; RL-06 and RL-15 PASS |
| 159 | `d4eb06a` | `ff0da68` | 2026-11-25 09:08 | docs: commit-id mapping after the author-email rewrite; git steering (Kiro IDE identity) |
| 160 | `ba0b0f0` | `eab5cb9` | 2026-11-25 15:24 | spec(incident-workflow-reconciliation): requirements, design, tasks; read-only audit of the 10 stuck incidents |
| 161 | `8f22eae` | `0ae7f8e` | 2026-11-25 15:26 | spec(historical-alert-reconciliation): requirements, design, tasks; read-only audit of the 4 firing alerts (R12 is support-agent /health, not GT-F003) |
| 162 | `942bc35` | `1eb7cc7` | 2026-11-25 15:27 | spec(playwright-console-acceptance): requirements, design, tasks |
| 163 | `221bc68` | `e5479ec` | 2026-11-25 15:28 | spec(layertrace-live-acceptance): requirements, design, tasks for RL-04 |
| 164 | `31fe848` | `cd90e1b` | 2026-11-25 17:18 | incident workflow reconciliation: evidence-bound plan (RB/RH), admin-only apply, recovery evidence and attribution in the console |
| 165 | `1ec8db5` | `cde2553` | 2026-11-25 17:32 | historical alert governance: R12 recovery basis, security review to 'contained' (migration 0005), business vs security split |
| 166 | `4f3bf61` | `6c825ba` | 2026-11-25 17:51 | feat(web): Playwright console acceptance (C) |
| 167 | `b67025c` | `37ca368` | 2026-11-25 19:00 | fix(layertrace): RL-04 adapter defects G1-G6 and a real-process rehearsal (D) |
| 168 | `35bc62d` | `22b1852` | 2026-11-25 19:08 | spec(layertrace-live-acceptance): task 5 done (CI 45680937025) |
| 169 | `4f318c9` | `ba8770f` | 2026-11-25 19:10 | docs: RL-04 rehearsal note in README.zh-CN and ghosttrace tasks 4.5 |
| 170 | `6ca013b` | `c2ffdcd` | 2026-11-26 01:15 | Merge remote-tracking branch 'origin/feat/incident-workflow-reconciliation' into integration/2026-11-26 |
| 171 | `1d801c8` | `743a4c3` | 2026-11-26 01:17 | Merge remote-tracking branch 'origin/feat/historical-alert-reconciliation' into integration/2026-11-26 |
| 172 | `fd754eb` | `bc0c6e0` | 2026-11-26 01:17 | Merge remote-tracking branch 'origin/feat/playwright-console-acceptance' into integration/2026-11-26 |
| 173 | `7c20b2e` | `b01c439` | 2026-11-26 01:17 | Merge remote-tracking branch 'origin/feat/layertrace-live-acceptance' into integration/2026-11-26 |
| 174 | `111b303` | `23e7013` | 2026-11-26 01:29 | spec(transaction-commit-before-response): P0 audit, requirements, design, tasks |
| 175 | `df349bf` | `8faa1bb` | 2026-11-26 01:47 | fix(api): critical writes commit before the response is sent (P0) |
| 176 | `6c33e1e` | `1219f34` | 2026-11-26 01:52 | Merge remote-tracking branch 'origin/fix/transaction-commit-before-response' into integration/2026-11-26 |
| 177 | `03a918e` | `df74275` | 2026-11-26 02:03 | docs: phase-3 integration report; README, limitations, RL record, spec tasks and Kiro log synced to integration CI 45738680851 |
| 178 | `3eb5e73` | `205c63b` | 2026-11-26 02:15 | docs(ghosttrace spec): RL sync line for 2026-11-26 (no RL change) |
| 179 | `3130398` | `149189b` | 2026-11-26 02:25 | spec(transaction-commit-before-response): second-round classification of the remaining 23 write routes |
| 180 | `8bd5777` | `a9fe7dc` | 2026-11-26 02:39 | fix(api): commit before response for writes whose clients act on the 2xx; ADR-0018 reuse ratio |
| 181 | `57d73ca` | `b4f5460` | 2026-11-26 03:04 | docs: pre-deploy report and evidence (backup, restore drill, 0005 drill); status docs synced to main 8bd5777 (CI 45743931762) |
| 182 | `336aff8` | `3bf1f5a` | 2026-11-26 03:19 | docs(ghosttrace spec): RL sync line names the undeployed release version |
| 183 | `4a0f0ea` | `e3020b8` | 2026-11-26 03:50 | docs: formal deploy of 336aff8 (feature code 8bd5777) on the lab host: evidence, acceptance report, A dry-run plan; status docs synced |
| 184 | `1bf29c6` | `000a7e2` | 2026-11-26 03:57 | spec(A,B): record the deploy, backup, 0005 migration and dry-run progress |
| 185 | `694caba` | `ea46c0c` | 2026-11-26 04:25 | docs: post-deploy acceptance A/B/C/D: reconciliation evidence audit, R12 recovery, R14 review list, live judge run 4/4, D2 plan for 336aff8 |
| 186 | `e6a982a` | `07533fe` | 2026-11-26 04:32 | docs: live judge run in README.zh-CN; D2 plan update noted in D tasks |
| 187 | `129c888` | `9ba4b3c` | 2026-11-26 06:22 | docs: A reconciliation applied, D2 on the lab host PASS (RL-04 PASS), R14 review steps |
| 188 | `06a5fc1` | `c5ff143` | 2026-11-26 07:41 | docs: R14 review read-only check; final smokes in progress (GT-F004 PASS, GT-F001 awaiting approval) |
| 189 | `3025712` | `e8a1d29` | 2026-11-26 07:42 | docs: R14 security review done by the owner; final smokes status in remote-lab-pending |
