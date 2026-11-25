# Lab evidence 2026-11-22 — causal-evidence validator and LLM-diagnosis-driven patch (P0)

Lab host: EC2 (single VM, see `docs/plan/remote-lab-pending.md`). Owner-authorised session
("我都授权", 2026-11-22). Control plane and runner at branch `feat/llm-diagnosis-driven-patch`
(`d1226e8`, driver `ad77875` for the rehearsal), which contains `feat/rca-causal-evidence`.
Model `deepseek-flash` (owner's key already on the host), RCA prompt `rca-v3`, patch prompt
`patch-v2`. Every file here is `mode: real`; it holds usage, outcome classes, validation results,
file/line and the proposed diff only (no prompt, reasoning text or secret). Failed runs are kept.

## RCA trials with the causal-evidence validator (`rca-v4`): 5 / 7, and 5 / 5 on a working setup

Judgement (driver label `rca-v4`, stricter than `rca-v3`): PASS = `llm.status == ok`, at least one
accepted LLM hypothesis at `src/support_target/order_api/repository.py`, **and no accepted
hypothesis at any other file**.

| Trial | Result | finish_reason | prompt / completion / reasoning tokens | LLM hypotheses (✓ accepted, ✗ rejected) | Restore |
|---|---|---|---|---|---|
| `rca-v4-1.json` | **FAIL** | – | – | no incident within 240 s (see below) | restored, verified, attested |
| `rca-v4-2.json` | **FAIL** | – | – | no incident within 240 s (see below) | restored, verified, attested |
| `rca-v4-3.json` | PASS | stop | 3034 / 3577 / 2566 | repository.py:79 ✓ ×2; a `:56` hypothesis ✗ (category `fault_injection` contradicts the rules) | restored, verified, attested |
| `rca-v4-4.json` | PASS | stop | 3030 / 1828 / 800 | repository.py:79 ✓ ×2; **lab_fault.py:56 ✗ (outer frame on the failing stack)** | restored, verified, attested |
| `rca-v4-5.json` | PASS | stop | 3025 / 1856 / 807 | repository.py:79 ✓ ×2; **lab_fault.py:56 ✗ (outer frame)** | restored, verified, attested |
| `rca-v4-6.json` | PASS | stop | 3024 / 2172 / 1117 | repository.py:79 ✓ ×3 | restored, verified, attested |
| `rca-v4-7.json` | PASS | stop | 3032 / 1587 / 575 | repository.py:79 ✓ ×2; **lab_fault.py:56 ✗ (outer frame)** | restored, verified, attested |

- The wrong root cause of the 2026-11-20 batches (`lab_fault.py:56`, accepted in 3 of 10 trials) was
  proposed again in 3 of these 5 trials and **rejected every time** with the reason "outer frame on the
  failing stack". Accepted wrong root causes: 0 / 5. The accepted hypotheses were the raising frame
  (`build_order_view`), and the RCA agreement was `agrees_with_rules` in every trial (same place, not
  just same file).
- Trials 1–2 failed for an infrastructure reason caused by the redeploy for this session: it used
  `make up` and dropped the host's compose override, so the API listened on `127.0.0.1` only and the lab
  services' telemetry was refused (no events after 16:49:59 UTC). Fixed by redeploying with
  `/etc/ghosttrace/compose.override.yaml`; the runbook now says so (`docs/runbooks/remote-lab.md`).
  Both experiments were restored and verified. They count as failures, not as excluded runs.

## LLM diagnosis drives the patch, up to approval (`ai-prepare --rehearsal`)

| File | Result | What happened |
|---|---|---|
| `rehearsal-ai-1.json` | **FAIL** | `POST /incidents/{id}/diagnoses` → 500: the driver reused the idempotency key of an older rehearsal #1 on a different incident. Two fixes: driver keys are now unique per execution (`ad77875`); the API answers `409 idempotency_key_reused` instead of 500 (branch `feat/job-recovery-hardening`, `50f03c2`). The experiment was then restored by hand (`rehearsal-ai-restore-1.json`, verified, attested). |
| `rehearsal-ai-2.json` | REHEARSAL_OK | GT-F001 real → LLM RCA `rules_and_llm`, 2 hypotheses accepted at repository.py:79, 1 rejected → reproduction real, 3/3 `500 KeyError` → **patch basis `source: llm`, hypothesis `llm_001`, `raising frame`, `agrees_with_rules`** → LLM patch v1 (one line, `row["tracking_status"]`) on the first attempt → real verification PASSED, `verified=true`, before 1/0, after 2/0, frozen regression 5/0, attestation `verified` → `awaiting_approval` → not approved (rehearsal) → experiment restored, verified, attested. |

This is the first real run in which a validated LLM diagnosis — not the rules' — was the basis of a
patch that passed real verification. The remaining step of RL-15 (owner approval and apply to
`business_recovered`) is a human decision and was not taken in this session.

## Model use

7 model calls for this part (5 RCA trials that reached the model, plus the rehearsal's RCA and patch;
trials 1–2 and rehearsal 1 never reached the model), all `finish_reason=stop` on the first attempt.
Spend estimated from token counts at list price: a few cents.
