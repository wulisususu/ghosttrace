# GhostTrace v1.0.0 — release notes (draft)

> Draft for the owner. The version name, the tagged commit and the publication are the owner's decisions.
> Tag only a `main` commit whose CI run is green; fill in the two placeholders below at that point.

- **Tagged commit:** `<main commit after the final docs merge>`
- **CI run on that commit:** `<GitHub Actions run id>` (backend, web, e2e, dependency-audit)
- **Deployed on the lab host:** `336aff8` (feature code `8bd5777`), on `main` now `3bf1f5a` / `a9fe7dc` after the
  2026-11-26 history rewrite (`docs/evidence/commit-id-map-2026-11-26.md`); the commits after it change only documents and evidence.

## What GhostTrace does

GhostTrace turns a failed AI-agent task into an incident with linked evidence. It diagnoses the incident with
deterministic rules, plus an optional LLM whose claims are checked against the evidence. It then reproduces the failure
in an isolated lab and generates a patch. The patch is verified with a before/after test in a hardened sandbox and
applied to the lab only after a human approves it. Lab target: a LangGraph support agent → MCP tools → Order API →
PostgreSQL.

## Verified on a real Docker lab host

One AWS EC2 VM, rootless lab Docker, model `deepseek-flash`. Source of truth: `docs/plan/remote-lab-pending.md`.

| Item | Result | Evidence |
|---|---|---|
| Lab host items RL-01–04, 06–11, 13–15 | PASS | `docs/plan/remote-lab-pending.md` |
| GT-F001 code bug, AI repair loop | 5/5 strict closed loops for RL-06 (runs 8–11, `ai-smoke-1`), plus `ai-final-1` on the release version | `docs/evidence/lab-2026-11-23/`, `lab-2026-11-25/`, `final-smokes-2026-11-26/` |
| GT-F002 MCP config fault, AI config repair | STRICT_PASS: run 4, `mcp-smoke-1`, `mcp-final-1` | `docs/evidence/lab-2026-11-24/`, `lab-2026-11-25/`, `final-smokes-2026-11-26/` |
| GT-F004 prompt injection via an order note | export executed 0 times, sentinel empty; AI Aegis `deny` | `docs/evidence/lab-2026-11-25/`, `final-smokes-2026-11-26/` |
| Apply-to-lab rollback drill | PASS (RL-13) | `docs/evidence/lab-2026-11-12/drill-1.json` |
| LayerTrace live adapter | PASS (RL-04, LayerTrace in replay mode) | `docs/evidence/rl04-2026-11-26-d2/` |

Every patch in these loops was approved and applied by the owner (approver role) in the console. The system has no
path for the agent to approve its own patch.

Final smokes on the release version (2026-11-26): 3/3 PASS. The audit hash chain verified ok at 2245 rows.

## Not done (see `docs/limitations.md`)

- NOT_RUN: AI Aegis sidecar container (RL-05), container probe on a real Docker daemon (RL-12), GT-F006 (repeated tool
  calls).
- One model, two repairable faults, one host. These are acceptance counts, not reliability figures.
- GT-F004: the model never attempted the export itself. The deny path on the host was shown by a scripted tool call and
  by `/security/decide`.
- Upstream reuse ratio accepted as measured (ADR-0018): whole tree 57.6 %, core 65.1 %.

## Tests

CI run 45831668998 on the rewritten `main` `e8a1d29` (2026-11-26), same counts as run 45743931762 on the release feature
code (`8bd5777`, now `a9fe7dc`): 793 backend tests, 79 console tests (Vitest), 103 Playwright end-to-end tests,
dependency audit (no known vulnerabilities) and secret scan (0 findings), all passed. The CI run on the tagged
commit is filled in above when the tag is made. The live judge read-only run passed 4/4 against the public site
(`docs/evidence/browser-2026-11-26/`).

## Try it

- Hosted console, read-only judge account: https://gt.wulisu.top (credentials in the Devpost testing field only).
- Local run, acceptance checks and the real lab: `docs/submission/judges.md`.

## Commit ids

`main` was rewritten on 2026-11-26: every commit now has the author `Kiro IDE <kiro-ide@ghosttrace.invalid>`, with trees,
dates and messages unchanged. Documents and evidence keep the ids current when they were written;
`docs/evidence/commit-id-map-2026-11-26.md` maps all of them.

## Built on

- LayerTrace `2c50073` (Apache-2.0): evidence correlation and the diagnosis engine, vendored with its upstream tests.
- AI Aegis (`ai-aegis==1.0.3`, Apache-2.0): tool-execution policy, Guardian, skill scanner, path safety; audit chain
  and approvals adapted to PostgreSQL.
- See `NOTICE`, `THIRD_PARTY_NOTICES.md` and `docs/upstream-integration.md`.

## Owner checklist before publishing

1. Merge the final docs branch into `main` and wait for green CI on the merge commit.
2. `git tag -a v1.0.0 <commit> -m "GhostTrace v1.0.0"`, then push the tag.
3. Create the GitHub release from the tag with these notes, with both placeholders filled.
4. Decide the personal-data items in `docs/submission/public-release-check.md` before making the repository public,
   including the two `integration/*` branches on GitHub that still carry the old author identities.
