# Lab evidence 2026-11-20 — LLM RCA after llm-rca-empty-output-fix

Lab host: EC2, control plane at `8c184ba` (branch `fix/llm-rca-empty-output`), driver `c613f66`
(`scripts/lab/driver.py rca-trial`). Model `deepseek-flash` (owner's key already on the host), prompt
`rca-v2`, `RCA_MAX_TOKENS=4000`, at most 2 attempts per diagnosis. Owner-authorised scope: 2 probes +
5 GT-F001 trials, model spend ≤ $4. Every file here is `mode: real`; it holds usage, outcome classes,
validation results and file/line only (no prompt, model output, reasoning text or secret).

Judgement (spec `.kiro/specs/llm-rca-empty-output-fix`, task 5.3): PASS = `llm.status == ok` and at
least one accepted LLM hypothesis at `src/support_target/order_api/repository.py`.

## Investigation probes (task 5.2)

| File | Reasoning flag | Result | finish_reason | prompt / completion / reasoning tokens | Latency |
|---|---|---|---|---|---|
| `rca-probe-1.json` | off (`provider_default`) | PASS | stop | 3011 / 1384 / 638 | 7.6 s |
| `rca-probe-2.json` | `deepseek_thinking` + `disabled` | PASS | stop | 2994 / 422 / – (none returned) | 3.1 s |

- The endpoint accepted `thinking: {"type": "disabled"}` (HTTP 200, no `reasoning_content`).
- With the flag off, `rca-v2` already answered on the first attempt using about a third of the 4000-token
  budget, so the earlier `finish_reason=length` failures (RL-15 runs 1–2, prompt `rca-v1`) are not
  reproduced. Which part of the change (prompt vs context) removed them was not isolated.
- The host `.env` was backed up before probe 2 and restored after it (sha256 matched the backup); api and
  worker no longer carry the flag; `/health/ready` 200; runner active. Decision: the flag stays **off**;
  the five acceptance trials ran with the default request.

## Acceptance trials (task 5.3): 4 / 5 PASS

| Trial | Result | Attempts | finish_reason | prompt / completion / reasoning | LLM hypotheses (accepted?) | Restore |
|---|---|---|---|---|---|---|
| `rca-llm-1.json` | PASS | 1 (ok) | stop | 3002 / 1502 / 564 | repository.py:79 ✓, :79 ✓, :65 ✓ | restored, verified, attested |
| `rca-llm-2.json` | PASS | 1 (ok) | stop | 3006 / 1755 / 694 | repository.py:79 ✓, lab_fault.py:56 ✓, repository.py:65 ✓ | restored, verified, attested |
| `rca-llm-3.json` | PASS | 1 (ok) | stop | 3004 / 1750 / 710 | repository.py:79 ✓, /app/…/lab_fault.py ✗ (outside allowed paths), repository.py:79 ✓ | restored, verified, attested |
| `rca-llm-4.json` | **FAIL** | 1 (ok) | stop | 3010 / 1537 / 529 | /app/…/repository.py:79 ✗ ×2 (outside allowed paths), /app/…/lab_fault.py ✗ (outside paths, category contradicts rules) | restored, verified, attested |
| `rca-llm-5.json` | PASS | 1 (ok) | stop | 3003 / 1878 / 875 | repository.py:79 ✓, :65 ✓, /app/…/lab_fault.py ✗ (outside paths, category contradicts rules) | restored, verified, attested |

- Model output: 5/5 complete JSON on the first attempt (`ok`, `finish_reason=stop`); the bounded retry was
  never needed. No `truncated`, `empty_output`, `invalid_json`, `schema_invalid` or `timeout`.
- Trial 4 failed because the model cited the container runtime path (`/app/src/...`) instead of the
  repository path; the validator rejected it as outside the allowed paths and the diagnosis stayed
  `rules_only`. This is a real FAIL and is kept as one.
- Trial 2 shows that "accepted" is not "correct": a hypothesis at `lab_fault.py:56` (the GT-F003 fault
  middleware, inside the allowed paths and present in the stack) passed the validator. The validator
  checks evidence ids, scope, line existence and category, not whether the location is the root cause.
- Every trial restored the lab (`restored`, restore verified and attested); the runner stayed active.

## Second batch after the path fix (prompt `rca-v3`, host at `3abb8f7` / driver `ba39e5d`): 5 / 5 PASS

Owner-authorised re-run after trial 4's failure. Deployed api + worker only (runner not restarted, no
other host configuration changed); reasoning flag off.

| Trial | Result | finish_reason | prompt / completion / reasoning | LLM hypotheses (accepted?) | Path mapped? | Restore |
|---|---|---|---|---|---|---|
| `rca-v3-1.json` | PASS | stop | 3040 / 2261 / 1126 | repository.py:79 ✓ ×2, lab_fault.py:56 ✓ | no | restored, verified, attested |
| `rca-v3-2.json` | PASS | stop | 3019 / 1777 / 680 | repository.py:79 ✓, :79 ✗ (category `deployment.configuration_drift` contradicts rules), :65 ✓ | no | restored, verified, attested |
| `rca-v3-3.json` | PASS | stop | 3032 / 1775 / 814 | repository.py:79 ✓ ×2, lab_fault.py:56 ✗ (category `fault_injection` contradicts rules) | no | restored, verified, attested |
| `rca-v3-4.json` | PASS | stop | 3024 / 1827 / 833 | repository.py:79 ✓, :68 ✓, lab_fault.py:56 ✓ | no | restored, verified, attested |
| `rca-v3-5.json` | PASS | stop | 3028 / 1476 / 472 | repository.py:79 ✓ ×3 | no | restored, verified, attested |

- All five answers complete on the first attempt; the largest used 2261 of 4000 completion tokens.
- In this batch the model always wrote repository paths, so the new validator mapping never ran
  (`notes` empty in all five). The improvement over the first batch comes from the `rca-v3` prompt rule;
  the mapping is proven only by unit tests. Five trials are too few to say the container-path failure
  (1 in the first 5) is gone.
- `lab_fault.py:56` (GT-F003 fault middleware, not the GT-F001 root cause) was accepted in trials 1 and 4
  and rejected on category in trial 3: the "accepted is not correct" gap remains (P0-03).

## Model usage (rolling 24 h on the host, all purpose `rca`)

Both batches and the probes: 12 requests, 36 173 prompt + 19 344 completion tokens, about **$0.03** at the
peak list price. The first batch and the probes alone: 7 requests, 21 030 prompt + 10 228 completion tokens. At the DeepSeek peak list price
($0.30 / 1M input cache-miss, $1.20 / 1M output) that is about **$0.02**. `llm_usage.cost_usd` is 0 because
the default profile has no unit price; the new hard caps (400 000 tokens, 200 requests per 24 h) applied.

## Not run

- Task 5.4 (LLM patch → real verification → `awaiting_approval` from a PASS trial): NOT_RUN. Every trial
  restored its fault; continuing needs a new GT-F001 injection whose 1800 s TTL starts at once, so it
  waits until the owner can approve within the TTL.
