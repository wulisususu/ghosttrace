# Devpost submission — draft (English)

> Draft for the owner to edit and paste into Devpost. Every claim below is backed by a file in this repository; the
> pointers in *Evidence* lines are for the owner and the judges and can be dropped from the pasted text.
> Items in `<angle brackets>` are the owner's to fill in. Track: **Frankenstein**.
> The Kiro paragraph is left to the owner (final-delivery task 3 was skipped on 2026-11-26).

## Tagline

Evidence-driven failure diagnosis, reproduction and human-approved repair for AI agents, stitched together from an
observability engine and an agent-security engine.

## Inspiration

When an AI agent fails, the failure crosses layers: the model, an MCP tool, a business API, a database. Logs show
symptoms, not causes. A patch that "looks right" proves nothing until the failing request has been replayed against it.
We wanted a system that refuses to call anything fixed without evidence.

## What it does

GhostTrace watches a LangGraph support agent (agent → MCP tools → Order API → PostgreSQL). When a user task fails, it:

1. turns the failure into an **incident** with linked traces, tool calls, HTTP errors and container identity;
2. **diagnoses** it with deterministic rules. An LLM may propose a root cause, but a validator accepts it only if the
   evidence supports it (file, function, line);
3. **reproduces** the failure in an isolated lab, at least 3 times with the same input;
4. asks the LLM for a **patch**, written into a disposable git worktree and checked by a diff policy and an AI Aegis
   risk scan;
5. **verifies** the patch in a hardened sandbox. It must fail before the fix, pass after it, and pass a frozen
   regression set;
6. waits for a **human approver**. The approval is single-use and bound to the patch digest and the baseline commit;
7. applies the patch to the lab in stages (`deployed → health_verified → business_recovered`). It rolls back
   automatically if the live lab is unhealthy;
8. closes the incident only through the recovery gate: every alert recovered by a success of its own operation, plus a
   stable window.

Every tool call the agent makes passes AI Aegis policy first; a denied call is not executed. Every step is written to a
hash-chained audit log.

*Evidence (code → tests → real runs):*

| Step | Code | Tests | Real runs |
|---|---|---|---|
| 1 incident | `src/ghosttrace/incidents/`, `src/ghosttrace/_vendor/layertrace/` | `tests/integration/test_incident_detection.py` | `docs/evidence/final-smokes-2026-11-26/` |
| 2 diagnosis + LLM validator | `src/ghosttrace/diagnosis/`, `src/ghosttrace/rca/validator.py` | `tests/unit/test_rca_validator_paths.py`, `tests/integration/test_rca_llm.py` | RL-15 in `docs/plan/remote-lab-pending.md` |
| 3 reproduction | `src/ghosttrace/reproduction/` | `tests/integration/test_repro_and_patch.py` | `docs/evidence/lab-2026-11-23/` |
| 4 patch + diff policy + Aegis scan | `src/ghosttrace/repair/` | `tests/unit/test_diff_policy.py` | RL-15 |
| 5 sandbox verification | `src/ghosttrace/verification/`, `src/ghosttrace/runner/executors/docker.py` | `tests/unit/test_verification_verdict.py`, `tests/unit/test_sandbox_mount_policy.py` | RL-06 |
| 6 approval bound to digest + baseline | `src/ghosttrace/approval/service.py` | `tests/integration/test_approval_and_lab.py` | every applied patch, `docs/limitations.md` ("AI patches applied") |
| 7 staged apply + rollback | `src/ghosttrace/approval/lab_apply.py`, ADR-0013 | `tests/integration/test_lab_apply_saga.py` | `docs/evidence/lab-2026-11-12/drill-1.json` (RL-13) |
| 8 recovery gate | `src/ghosttrace/incidents/recovery_evidence.py`, ADR-0017 | `tests/integration/test_alert_recovery.py`, `tests/unit/test_mcp_recovery_evidence.py` | `docs/evidence/final-smokes-2026-11-26/` |
| tool policy, denied = not executed | `src/ghosttrace/sdk/guard.py`, `src/ghosttrace/security/` | `tests/integration/test_security_api.py`, sentinel checks in `examples/customer-support-agent/tests/` | GT-F004, `docs/evidence/final-smokes-2026-11-26/gt-f004-final-1.json` |
| audit chain | `src/ghosttrace/audit/chain.py` | `tests/integration/test_commit_before_response.py` | chain ok at 2245 rows, `docs/evidence/final-smokes-2026-11-26/README.md` |

## How we built it

- **Frankenstein parts.**
  - LayerTrace (`2c50073`, Apache-2.0) supplies the evidence correlation and diagnosis engine: identity, causal scope,
    the recovery gate, YAML rules. It is vendored with its upstream tests.
  - AI Aegis (`ai-aegis==1.0.3`, Apache-2.0) supplies tool-execution policy, Guardian injection detection, the skill
    scanner and path safety.
  - GhostTrace's own part is the seam between them: OTLP ingestion, the LLM hypothesis validator, reproduction
    manifests, patch generation, before/after verification, the approval workflow, the lease job queue, the remote lab
    runner and the console.
  - Credits: `NOTICE`, `THIRD_PARTY_NOTICES.md`, `docs/upstream-integration.md`.
- **Stack.** Python 3.12, FastAPI, SQLAlchemy 2, PostgreSQL 16, React + TypeScript, Docker (rootless lab runner), model
  `deepseek-flash` through an OpenAI-compatible API.
- **Kiro.** `<owner: describe the Kiro usage honestly; see docs/kiro-usage.md>`. What is in the repository:
  - 16 specs in `.kiro/specs/`, each with requirements, design and tasks; later specs were committed before their
    implementation;
  - 5 steering files in `.kiro/steering/` (product, architecture, quality, security, git);
  - 3 hooks in `.kiro/hooks/` (block edits of vendored upstream code, ruff on save, status-docs reminder).
  - `<owner: disclose the other AI tools used, e.g. Claude Code sessions 2026-11-20 – 2026-11-24 and 2026-11-26>`.

## Challenges we ran into

- **False recoveries.** An early version let one tool's success close another tool's alert. The independent audit of a
  passing run caught it. The fix made every alert need its own operation's success (`docs/adr/0017-tool-scoped-r3-recovery.md`,
  amendment 2026-11-24).
- **Commit after response.** FastAPI committed the transaction after the 2xx was sent, so a client could act on state
  that might still roll back. Fixed for the critical write routes (spec `transaction-commit-before-response`).
- **LLM patches that look right.** In 5 GT-F001 runs the model's first patch renamed a public response field. It passed
  the diff policy and the AI Aegis scan, then failed real verification. The regenerated patch, fed that failure,
  verified (`docs/limitations.md`, "AI patch first attempts").

## Accomplishments that we're proud of

On a real Docker lab host (AWS EC2):

- GT-F001 (code bug): 5/5 strict closed loops plus a final smoke on the release version;
- GT-F002 (MCP config fault): 3 strict closed loops;
- GT-F004 (prompt injection in an order note): the dangerous export executed 0 times;
- an automatic rollback drill (RL-13);
- the LayerTrace live adapter against a running LayerTrace in replay mode (RL-04).

Every patch was approved by a human. The agent cannot approve its own work. Results are in
`docs/plan/remote-lab-pending.md` and `docs/evidence/`.

## What we learned

A "passed" label needs an independent check. Our strict checker and alert-by-alert audits found defects that the
happy-path tests missed.

## What's next

- AI Aegis as a sidecar container (RL-05);
- the container probe on a real Docker daemon (RL-12);
- detecting repeated tool calls (GT-F006);
- more models and more fault classes. See `docs/limitations.md`.

## Built with

python, fastapi, postgresql, sqlalchemy, react, typescript, docker, langgraph, mcp, opentelemetry, layertrace,
ai-aegis, kiro

## Try it out

- Repository: `<public GitHub URL>`, release `<v1.0.0 tag URL>`
- Console (read-only judge account): https://gt.wulisu.top — credentials in the Devpost testing-instructions field
  only: `<owner>`
- Video: `<YouTube URL>`

## Testing instructions for judges

1. Open https://gt.wulisu.top and sign in with the viewer account from the private field.
2. Open **Guide** for a walk-through of one recorded closed loop.
3. In **Incidents**, open incident `72f30fe2` (GT-F002 final smoke) or `5e474808` (GT-F001 final smoke). The timeline
   shows each step with its audit sequence number. **Repair** shows the diff, the digest, the verification result and
   who approved.
4. The judge account is read-only. Injecting faults and approving patches need the operator and approver roles.
