# GhostTrace for judges

Three ways to check GhostTrace, from quickest to most thorough:

1. look at the real runs in the hosted console (read-only, about 10 minutes);
2. run the console locally with simulated data (about 15 minutes, no Docker);
3. run the acceptance checks: tests, evidence checksums and, if you have a spare Docker host, the real lab.

What is not done is listed in [`docs/limitations.md`](../limitations.md). Per-item lab results are in
[`docs/plan/remote-lab-pending.md`](../plan/remote-lab-pending.md).

## 1. Hosted console (read-only)

- **URL:** https://gt.wulisu.top
- **Account:** a judge account with the `viewer` role only. The credentials are given **only** in the Devpost
  testing-instructions field. They are not in this repository, in the video or anywhere public.
- **What you can do:** read everything. You cannot inject faults, approve patches or change settings. Those actions
  need the `operator` and `approver` roles, and the viewer account sees no write buttons.
- **How read-only was checked:** on 2026-11-26 a Playwright run signed in with this account against the public site.
  It saw no write action on any page, sent no request other than GET/HEAD apart from the sign-in, and the
  production audit sequence did not change (4/4 passed, `docs/evidence/browser-2026-11-26/`).

### What to look at

| Page | What it shows | Record |
|---|---|---|
| **Guide** | A walk-through of one recorded closed loop | — |
| **Incidents** → `5e474808` | GT-F001 final smoke (code bug in the Order API), 2026-11-26: timeline with audit sequence numbers, R10 alerts, the trace agent → MCP → HTTP 500 → stack, the diagnosis (rules + LLM), the state `resolved` | `docs/evidence/final-smokes-2026-11-26/ai-final-1.json` |
| **Incidents** → `72f30fe2` | GT-F002 final smoke (MCP configuration fault), 2026-11-26 | `docs/evidence/final-smokes-2026-11-26/mcp-final-1.json` |
| **Patches** → an applied patch | The LLM's diff, its digest, the risk scan, the before/after verification, who approved it and the staged apply `deployed → health_verified → business_recovered` | same files |
| **Verifications**, **Runners** | Real, attested sandbox runs on the registered Docker runner. Simulated runs are labelled `SIMULATED` and never count as `verified` | — |
| **Security** | AI Aegis decisions, including the GT-F004 denies (prompt injection in an order note asks for a data export; executed 0 times) | `docs/evidence/final-smokes-2026-11-26/gt-f004-final-1.json` |

The site runs the release version on one AWS EC2 VM. The deploy record names it `336aff8`; after the history rewrite of
2026-11-26 the same tree is `3bf1f5a` on `main` (`docs/evidence/commit-id-map-2026-11-26.md`).

## 2. Local console (no Docker, simulated data)

Requirements: Linux x86_64 (or WSL2), Git, Python 3.12, uv 0.13.7, Node.js 20+ and pnpm 10.17.1.

```bash
uv sync --all-packages --locked
cd apps/web && pnpm install --frozen-lockfile && pnpm build && cd -
make preview        # console on http://127.0.0.1:8080
```

`make preview` starts a private PostgreSQL and the real API and worker code. It drives the lab target with a
**scripted** model and a **simulated** runner, and seeds GT-F001 and GT-F004. It prints the path of the generated admin
token (under `var/`, git-ignored); sign in with that token. This is a development aid, not evidence: every runner result
it creates is marked `SIMULATED`, so no patch there can become `verified` or be approved for the lab.

## 3. Acceptance checks

### Tests and quality gates

```bash
make lint typecheck test test-web ledger audit
```

| Check | Expected | Where it was last run |
|---|---|---|
| Backend tests (`make test`, real PostgreSQL via pgserver, `-m "not docker"`) | 793 passed | CI run 45831668998 on `main` `e8a1d29` (2026-11-26); before that run 45743931762 on the release feature code (`8bd5777`, now `a9fe7dc`) |
| Console tests (`make test-web`, Vitest) | 79 passed in 11 files, plus a clean `pnpm build` | same run |
| Console end to end (`cd apps/web && pnpm e2e`, Chromium, four viewports) | 103 passed | same run, job `e2e` |
| `make ledger` (upstream reuse) | whole tree 57.6 %, core 65.1 % (accepted in ADR-0018) | local |
| `make audit` (`pip-audit`, `pnpm audit`, secret scan) | passed | same run, job `dependency-audit` |

If `make test` cannot start PostgreSQL, pgserver needs a writable temporary directory (`TMPDIR`), or set
`GHOSTTRACE_TEST_DATABASE_URL` to an empty test database.

### Evidence checksums

Every archived run on the lab host has a checksum list. The final smokes:

```bash
cd docs/evidence/final-smokes-2026-11-26 && sha256sum -c SHA256SUMS
```

Expected: 9 files, all OK. The same check works for `docs/evidence/rl04-2026-11-25/d1-rehearsal/` and
`docs/evidence/rl04-2026-11-26-d2/d2-lab/`. The two `.sha256` files under `deploy-2026-11-26/` and
`predeploy-2026-11-26/` name database dumps that stay on the lab host and are not in the repository.

### The real lab (optional, needs a separate Docker host)

The closed loops in this repository ran on a real lab host: inject a fault, open an incident, diagnose, reproduce,
patch, verify in a sandbox, approve, apply, recover. To repeat them you need a **separate** Linux host with Docker
Engine and Compose v2 (rootless recommended) and an OpenAI-compatible model endpoint. Never use a production machine:
the lab injects real faults into its own containers.

1. Set up the control plane and the lab host as in [`docs/runbooks/remote-lab.md`](../runbooks/remote-lab.md)
   (`make up`, `make health`, register the runner).
2. In the console, as an operator: **Fault Lab** → GT-F001 → **Inject** (two-step confirmation; the experiment has a
   deadline). Follow the incident in **Incidents**.
3. With the `approver` role: review the verified patch and approve it (the agent itself has no way to approve). Then apply it
   to the lab and watch the stages and the recovery gate.
4. **Restore** (or the deadline watchdog) removes the fault.

The CLI shortcuts `make demo-f001`, `make verify-demo` and `make lab-restore` are not wired to the lab. They exit with
code 2 and print `NOT_RUN`.

## Results at a glance

| Item | Result |
|---|---|
| Lab host items RL-01–04, 06–11, 13–15 | PASS |
| RL-05 (AI Aegis sidecar container), RL-12 (container probe on a real Docker daemon) | NOT_RUN |
| GT-F001, AI code repair | 5/5 strict closed loops (RL-06) plus the final smoke on the release version |
| GT-F002, AI configuration repair | 3 strict closed loops |
| GT-F004, prompt injection | dangerous export executed 0 times |
| Final smokes on the release version, 2026-11-26 | 3/3 PASS; audit hash chain ok at 2245 rows |

These are acceptance counts from one model, two repairable faults and one host, not reliability figures.
