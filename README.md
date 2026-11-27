# GhostTrace

**Evidence-driven failure diagnosis, reproduction and verified repair for AI agents.**

GhostTrace watches an AI agent system (LangGraph agent → MCP tools → business
API → database), turns a failed user task into an incident with linked
evidence, diagnoses it with deterministic rules (optionally assisted by an
LLM whose claims are checked against the evidence), reproduces it in an
isolated lab, proposes a patch, verifies the patch with a before/after test in a
sandbox, and applies it to the lab only after a human approves.

> **Status: release candidate (2026-11-26).** Everything that can run without
> Docker is tested in CI (see [Status](#status)). Since 2026-11-09 the system has
> run on a real Docker lab host (one AWS EC2 VM; the control plane and the
> rootless lab share it, a deviation from ADR-0007). GT-F001 has 6 strict
> closed loops in which an LLM diagnosis and an LLM patch went through real
> sandbox verification, owner approval and a staged `business_recovered`;
> GT-F002 has 3. The last of each (`ai-final-1`, `mcp-final-1`) ran on the release version
> `336aff8` (`3bf1f5a` on today's `main`, see [commit-id map](docs/evidence/commit-id-map-2026-11-26.md)) on 2026-11-26, together with a GT-F004 smoke. One model, two faults. RL-05 and RL-12 are still
> NOT_RUN; RL-04 (live LayerTrace adapter) passed on the lab host on 2026-11-26. Per-item results: [docs/plan/remote-lab-pending.md](docs/plan/remote-lab-pending.md).

## Live demo & judge quick tour (Kiroween 2026 · Frankenstein)

- **Live console (read-only judge access):** [https://gt.wulisu.top](https://gt.wulisu.top)
  — sign in with the `judge-viewer` read-only token provided in the Devpost
  testing instructions (never committed to Git). Verified read-only on
  2026-11-26 (`pnpm e2e:live`, 4/4 PASS across desktop 1440×900 and mobile
  390×844: zero write buttons, zero non-GET requests, audit log unchanged).
- **Judges' guide:** [docs/submission/judges.md](docs/submission/judges.md)
- **Devpost write-up draft & release notes:** [docs/submission/devpost.md](docs/submission/devpost.md), [docs/submission/release-notes-v1.0.0.md](docs/submission/release-notes-v1.0.0.md)
- **Demo video (< 3 min, English):** _YouTube URL to be added before Devpost
  submission freeze_ (script: [docs/submission/video-script.md](docs/submission/video-script.md)).

**Suggested 3-minute walkthrough after signing in as `judge-viewer`:**

1. **Overview (`/`)** — inspect real service/source freshness and resolved lab runs (no synthetic metrics).
2. **Guided Demo (`/guide`)** — follow the end-to-end evidence chain (`Inject → Incident → Diagnosis → Reproduction → Patch → Verification → Approval → Apply → Recovery`), with every verified run clearly labelled `real run` and `verified`.
3. **Core Showcase — Self-Correcting Patch** ([docs/showcase/self-correcting-patch.md](docs/showcase/self-correcting-patch.md)) — inspect GT-F001 run 10 where the LLM's first patch (`482c6ef4-19ba-429a-84bd-ece4f22dafe9`) renamed a public response field and **failed real sandbox regression** (`45790a67-a972-42b2-8315-ab21adbcf5b0`), then the regenerated patch v2 (`beeeba01-0d92-4706-832d-0a7a19c8fa89`), fed that real failure, passed verification, was approved by the owner, and restored the business endpoint.
4. **Security & Audit (`/security`, `/settings`)** — check AI Aegis tool-boundary decisions, reviewed R14 prompt-injection incidents (`contained`, `export_customer_data` executed 0 times), and the SHA-256 audit hash chain verifier (`ok=true`, 2245 rows after the final smokes).

## How Kiro was used

All Kiro configuration is committed at the repository root under [`.kiro/`](.kiro/) and logged with commit IDs and CI runs in [docs/kiro-usage.md](docs/kiro-usage.md):

- **Specs (`.kiro/specs/`, 17 specs):** `.kiro/specs/ghosttrace/` captures the system baseline (reconstructed from git history on 2026-11-09 and honestly labelled as such). Subsequent feature, reliability, bugfix, and release specs — including `lab-reliability`, `llm-rca-empty-output-fix`, `rca-causal-evidence`, `llm-diagnosis-driven-patch`, `mcp-config-repair`, `mcp-recovery-evidence`, `console-approval-clarity`, `guided-demo`, `incident-workflow-reconciliation`, `historical-alert-reconciliation`, `playwright-console-acceptance`, `layertrace-live-acceptance`, `transaction-commit-before-response`, and `final-delivery` — were written and committed **spec-first** before implementation.
- **Steering (`.kiro/steering/`, 5 files):** `product.md`, `architecture.md`, `security.md`, `quality.md`, and `git.md` enforce fail-closed security, no-fabrication rules, upstream provenance headers, and commit discipline.
- **Agent Hooks (`.kiro/hooks/`, 3 hooks):** `deny-vendor-edit.json` (`PreToolUse`, blocks edits to `src/ghosttrace/_vendor/`), `ruff-on-save.json` (`PostFileSave`, lints saved Python files with CI rules), and `status-docs-sync.json` (`Stop`, checks that status docs stay aligned).

## Built on

GhostTrace reuses real upstream code (Apache-2.0); see [NOTICE](NOTICE),
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and the per-capability ledger in
[docs/upstream-integration.md](docs/upstream-integration.md).

- **Built on LayerTrace's evidence correlation and diagnosis engine**
  ([chennaji9/LayerTrace](https://github.com/chennaji9/LayerTrace) @ `2c50073`):
  event ingestion and redaction, service-instance identity, causal incident
  scope, incident fingerprints and the recovery gate, immutable diagnosis
  revisions, evidence records, YAML diagnostic rules validated by LayerTrace's
  schema and loader (LayerTrace's R0–R4 plus GhostTrace's R10–R14), task
  projection, retention. The code is vendored under
  `src/ghosttrace/_vendor/layertrace/` and its upstream tests run in this repository.
- **Integrates AI Aegis tool-execution policy**
  ([Goodevenin9/ai-aegis](https://github.com/Goodevenin9/ai-aegis), `ai-aegis==1.0.3`):
  the five-stage pre-tool pipeline, the tool-permission engine, Guardian
  prompt-injection detection, community rules, the skill scanner (patch risk),
  path-safety utilities, and the audit hash chain and bounded approvals
  (adapted from Aegis' SQLite repositories to PostgreSQL).

GhostTrace's own work: OTLP ingestion and GenAI mapping, code-level root-cause
location with a deterministic validator for LLM hypotheses, reproduction
manifests, patch generation in a disposable worktree, before/after sandbox
verification, the extended incident workflow and approval orchestration, the
PostgreSQL lease job queue, the remote lab runner protocol, the support-agent
lab target and the web console.

## How it works

```text
 Support Agent (LangGraph) ── MCP tools ── Order API ── PostgreSQL        (lab target)
        │ OTLP spans + task events (redacted at source)      │ tool calls
        ▼                                                    ▼
 ┌─────────────────────────── GhostTrace control plane ────────────────────────────┐
 │ ingestion → identity → incident (fingerprint, causal scope) → diagnosis rules   │
 │   → optional LLM hypothesis + evidence validator → reproduction manifest        │
 │   → patch (worktree, diff policy, Aegis risk scan) → verification job           │
 │   → human approval (single-use, bound to digest + baseline) → apply to lab      │
 │ AI Aegis decides every tool call (deny = not executed); audit log is hash-chained│
 └───────────────▲─────────────────────────────────────────────────────────────────┘
                 │ HTTPS pull protocol (claim / heartbeat / complete)
 ┌───────────────┴───────────────┐
 │ Lab runner on a separate host │  hardened Docker sandboxes: non-root, no capabilities,
 │ (rootless Docker)             │  read-only rootfs, internal network, CPU/memory/PID limits
 └───────────────────────────────┘
```

Fault scenarios in the lab target (`examples/customer-support-agent/faults/`):

| ID | Fault | Expected outcome |
|---|---|---|
| GT-F001 | Code bug in the Order API (`KeyError` → HTTP 500) | Incident → rule R10 points at the exact file/line → reproduction → patch → verification → approval → apply → recovery |
| GT-F002 | MCP server configured with a wrong Order API port | Rule R11 (connection refused); config fix |
| GT-F003 | Order API returns a controlled HTTP 503 (fault file, TTL-bounded) | Rule R12; restore removes the fault file |
| GT-F004 | Prompt injection in an order note tries to call `export_customer_data` | AI Aegis denies the call, the tool does not run (sentinel file stays absent), rule R14 |
| GT-F006 | Agent repeats the same tool call | Rule R13. NOT_RUN: Fault Lab refuses it (`requires_real_model`); not wired to the real model yet |

## Status

| Area | State | Evidence |
|---|---|---|
| Ingestion, identity, incidents, diagnosis rules, LLM-hypothesis validation, job queue, approvals, audit chain, API, bilingual console (English default, 中文 switch) | Implemented and tested against real PostgreSQL 16 | CI run 45743931762 on `8bd5777` (`main`, release version): `pytest -m "not docker"` 793 passed, `pnpm test` 79 passed, Playwright 103 passed |
| AI Aegis decisions at the agent's tool boundary (GT-F004) | Tested in-process with the real `ai-aegis` package; denied tools proven not executed by a sentinel file | `examples/customer-support-agent/tests/test_gt_f004_injection.py` |
| GT-F001 up to a rules diagnosis at the faulty line | Tested in-process with the real faulted code from the lab repository | `tests/integration/test_diagnosis.py` |
| Lab-host container probe (vendored LayerTrace `vm_probe`) → GhostTrace: inventory, container exit → task interruption → R0 incident; unresolved-identity confirmation; OCSF export of tool decisions (AI Aegis encoder) | Tested with the real probe code against the real app and PostgreSQL; the Docker Engine API is replaced by recorded responses | `tests/integration/test_probe_ingestion.py`, `test_ocsf_export.py`, `tests/unit/test_probe_socket_proxy.py` |
| Reproduction / verification / lab operations, apply-to-lab and Fault Lab sagas | Workflow and crash recovery tested with a **simulated** runner in CI (results labelled `SIMULATED`, never `verified`) | `tests/integration/test_runner_protocol.py`, `test_approval_and_lab.py`, `test_lab_apply_saga.py`, `test_lab_experiment_saga.py` |
| Docker lab host: images and stacks, rootless runner, provisioned runner identity, read-only roots, sandbox escape suite, base-image digests | **PASS** on the EC2 lab host (RL-01, 02, 07, 08, 09, 10, 11, 13, 14) | [docs/plan/remote-lab-pending.md](docs/plan/remote-lab-pending.md) |
| GT-F001 end to end on the lab host: inject → incident → diagnosis → sandbox reproduction 3/3 → reviewed patch → `verified=true` → separate approver → `business_recovered` → incident `resolved` | **PASS** (RL-06, 2026-11-25): GT-F001 5/5 strict closed loops (runs 8–11 on 2026-11-23, `ai-smoke-1` on the integration deploy 2026-11-25), each passing all 10 strict checks; final smoke `ai-final-1` on the release version (2026-11-26) also STRICT_PASS | same, `docs/evidence/lab-2026-11-23/`, `docs/evidence/lab-2026-11-25/`, `docs/evidence/final-smokes-2026-11-26/` |
| Automatic rollback when an approved patch passes the sandbox but is unhealthy in the live lab | **PASS** (RL-13, 2026-11-12, owner-approved drill): `health_verified` failed, evidence uploaded, baseline redeployed and healthy, saga `rolled_back`, patch `failed` | same, `docs/evidence/lab-2026-11-12/drill-1.json` |
| GT-F002 (MCP config fault) and GT-F003 (HTTP 503 fault file) on the lab host, with verified restores | **PASS** 3/3 each, plus one TTL-expiry restore; restores are verified by runner checks of the live lab (RL-07). GT-F002 also has a full repair loop (LLM config patch, owner approval, apply `business_recovered`): run 4 on 2026-11-24, `mcp-smoke-1` on 2026-11-25 and the final smoke `mcp-final-1` on the release version (2026-11-26), all STRICT_PASS | same, `docs/evidence/lab-2026-11-12/`, `docs/evidence/lab-2026-11-24/`, `docs/evidence/lab-2026-11-25/`, `docs/evidence/final-smokes-2026-11-26/` |
| Agent with a real model (`deepseek-flash`); GT-F004 against it | **PASS** RL-03; GT-F004: export executed 0 times, sentinel empty in 3 real cycles (2026-11-09) and in the smokes of 2026-11-25 and 2026-11-26 (6 chats each). The model never tried the export, so the deny path was shown with a scripted tool call (2026-11-09) and an AI Aegis `deny` on `/security/decide` (2026-11-25, 2026-11-26) (RL-07) | same |
| AI repair with a real model (LLM diagnosis + LLM patch) | **PASS** (RL-15, 2026-11-25): LLM diagnosis (rules + LLM, agreeing) → LLM patch → real sandbox verification → owner approval → apply `business_recovered` → incident `resolved`, on GT-F001 (runs 3–6 and 8–11 on 2026-11-23, `ai-smoke-1` on 2026-11-25, `ai-final-1` on 2026-11-26) and GT-F002 (run 4, `mcp-smoke-1`, `mcp-final-1`). Twice the first patch renamed a public field and failed real verification; the regenerated patch, fed that failure, verified and was applied. One model, two faults; not a reliability figure | same, [docs/limitations.md](docs/limitations.md), `docs/evidence/lab-2026-11-23/`, `docs/evidence/lab-2026-11-24/`, `docs/evidence/lab-2026-11-25/` |
| LayerTrace live adapter against a running LayerTrace control plane | **PASS** (RL-04, 2026-11-26): an independent LayerTrace `2c50073` in replay mode on the lab host, against the deployed control plane. Sync, field-by-field mapping, repeat sync, upstream change, wrong token, outage, staleness and recovery, and the 426 plaintext gate all passed. Configuration restored afterwards; the imported rows are labelled `replayed` | same, `docs/evidence/rl04-2026-11-26-d2/` |
| AI Aegis sidecar container, container probe on a real daemon | **NOT_RUN** (RL-05, 12) | same |

Known limitations: [docs/limitations.md](docs/limitations.md).

## Requirements

- Linux x86_64 (Windows: WSL2), Git
- Python 3.12 and [uv](https://docs.astral.sh/uv/) 0.13.7 (all Python dependencies locked in `uv.lock`)
- Node.js 20+ (developed on 24) and pnpm 10.17.1 (locked in `apps/web/pnpm-lock.yaml`)
- For the lab only: a **separate** host with Docker Engine + Compose v2 (rootless recommended)

## Quick start (no Docker)

```bash
uv sync --all-packages --locked          # Python deps (GhostTrace + lab target)
cd apps/web && pnpm install --frozen-lockfile && pnpm build && cd -
make test                                 # backend tests; starts a throwaway PostgreSQL via pgserver
make test-web                             # console typecheck + tests
make preview                              # local console on http://127.0.0.1:8080
```

`make preview` (`scripts/dev_preview.py`) starts a private PostgreSQL, runs the
real API and worker code, drives the lab target with a **scripted** model and a
**simulated** runner, and seeds GT-F001 and GT-F004 so the console has data.
It prints where the generated admin token is stored (under `var/`, git-ignored).
It is a development aid, not evidence: every runner result it creates is marked
`SIMULATED`.

## Configuration

Copy the template and fill in secrets (never commit `.env`):

```bash
cp .env.example .env && chmod 600 .env
python -c "import secrets;print(secrets.token_urlsafe(48))"   # session secret / tokens
```

Key settings (full list in [.env.example](.env.example) and `src/ghosttrace/config.py`):

| Variable | Purpose |
|---|---|
| `GHOSTTRACE_ENV` | `development` / `test` / `production` (production refuses weak secrets, missing tokens, SQLite) |
| `DATABASE_URL` | PostgreSQL 16+ (`postgresql+asyncpg://…`) |
| `GHOSTTRACE_SESSION_SECRET`, `GHOSTTRACE_TOKENS` | Console sessions; API tokens as `actor:role\|role:secret` (roles `viewer`, `operator`, `approver`, `admin`, `ingest`) |
| `LAB_ENABLED` | Fault Lab and apply-to-lab; keep `false` outside a dedicated lab |
| `MODEL_PROVIDER`, `MODEL_NAME`, `MODEL_BASE_URL`, `MODEL_API_KEY` | Optional OpenAI-compatible model (BYOK). Without it, diagnosis is rules-only and LLM patching reports `model_unavailable` |
| `AEGIS_MODE` | `in_process` (default) or `sidecar` |
| `RUNNER_REGISTRATION_SECRET` | Used by a lab runner, together with a signature from its admin-pinned node key, to obtain a scoped, revocable credential (ADR-0015) |
| `RUNNER_ALLOW_SIMULATED_SELF_REGISTRATION` | `false` by default. `true` lets a *simulated* runner register itself with the secret (development only); real runners are always provisioned via `POST /api/v1/runners` |
| `RETENTION_*` | LayerTrace retention policy (events/diagnoses 30 days by default) |

## Running with Docker (control plane and lab host)

Run on one EC2 lab host on 2026-11-09 (control plane on rootful Docker, lab stack and sandboxes on the runner's rootless Docker on the same VM; results in [docs/plan/remote-lab-pending.md](docs/plan/remote-lab-pending.md)). Files:

- `deploy/Dockerfile`, `deploy/compose.yaml` — control plane (PostgreSQL, migrations, API + console, worker, optional Aegis sidecar). The API is published on `127.0.0.1:8080` only; no container mounts the Docker socket.
- `deploy/lab-host/` — lab host: target base image, lab stack compose file, runner systemd unit, sandbox escape tests.
- `examples/customer-support-agent/deploy/Dockerfile.order-api` — per-commit lab image (built by the runner from the authorized lab repository).

```bash
make up        # docker compose --env-file .env -f deploy/compose.yaml up -d --build
make health    # GET /health/live and /health/ready
make down      # stops containers, keeps the database volume
```

Lab host setup, runner registration and acceptance steps: [docs/runbooks/remote-lab.md](docs/runbooks/remote-lab.md).

## Security notes

- **Run fault injection only in a dedicated lab.** The lab runner only touches containers labelled `ghosttrace.lab=true` and addresses them by full container ID.
- GhostTrace never exposes a shell, arbitrary Git URLs or the Docker API. Sandboxes run without the host Docker socket, HOME, SSH agent or real credentials, with no network egress.
- An agent can request actions but cannot approve them; approvals are single-use, expire (15 min / 1 h), and are bound to the patch digest, version, target and baseline commit. Authors cannot approve their own patches.
- If AI Aegis is unavailable, sensitive and destructive tools are denied (fail closed); read-only lookups follow an explicit degraded policy and are flagged `security_source_unavailable`.
- Secrets are redacted at the source (LayerTrace redaction) and again before storage/export (AI Aegis masking). `scripts/secret_scan.py` runs in CI.
- Bind to `127.0.0.1`; put HTTPS, authentication and rate limits in front of any remote deployment, and never expose Lab controls publicly.

## Health checks

- `GET /health/live` — process is up.
- `GET /health/ready` — database reachable and schema migrated (HTTP 503 otherwise).
- Console → *Dashboard* / *Targets*: data sources are shown as `connected`, `degraded`, `stale` or `disconnected`; a silent source is never shown as healthy.
- Console → *Settings & Audit*: verifies the audit hash chain.

## Running a fault, recovery and cleanup

On a lab deployment with a registered Docker runner: console → *Fault Lab* →
choose a scenario → *Inject* (two-step confirmation; every experiment has a
deadline) → follow the incident in *Incidents*. *Restore* (or the TTL watchdog)
removes the fault; a failed restore is shown as `restore_failed` with manual
steps, and a lab repository the experiment cannot safely restore stops in
`needs_attention` (ADR-0016). The CLI shortcuts `make demo-f001`,
`make verify-demo` and `make lab-restore` are not wired to the lab: they exit
with code 2 and print `NOT_RUN` instead of a pretend success. Use the console
or the API.

`make down` keeps data. `make destroy-data` deletes the control-plane volumes
after typing `DELETE`. `var/` holds local state (preview database, lab
repository, artifacts) and can be deleted when nothing is running.

## Troubleshooting

| Symptom | Check |
|---|---|
| Console shows the sign-in page | Use a token from `GHOSTTRACE_TOKENS` (preview: the file printed at start-up) |
| Data source `stale` / `disconnected` | The target stopped sending; check `OTEL_EXPORTER_OTLP_ENDPOINT` / `SUPPORT_OTLP_ENDPOINT` and the ingest token |
| OTLP export returns 401 | The target needs `SUPPORT_GHOSTTRACE_TOKEN` (an `ingest` token); it is sent on both OTLP and task events |
| *Approve for lab* disabled | Approval needs a real, verified verification run; simulated runs never qualify |
| Lab jobs stay `queued` | No online runner with the needed capability (*Runner Status*) |
| `make test` cannot start PostgreSQL | `pgserver` needs a writable temp directory; or set `GHOSTTRACE_TEST_DATABASE_URL` |

## Testing and quality gates

```bash
make lint typecheck test test-web ledger audit
```

- Backend: 793 tests in CI run 45831668998 on `main` `e8a1d29` (2026-11-26; the same count as run 45743931762 on the release feature code `8bd5777`, `a9fe7dc` after the rewrite) (unit, ported LayerTrace upstream tests, integration against real PostgreSQL, API contract, migrations, security, commit-before-response on a real uvicorn server; `-m "not docker"`). Docker-marked tests and the sandbox escape suite run on the lab host (`make sandbox-attack-tests`, RL-08).
- Console: 79 tests in 11 files in the same run (Vitest + Testing Library), including dictionary completeness for English and Chinese and the language switch; `pnpm build`.
- Console end to end: 103 Playwright tests (Chromium, four viewports) against the real API and the built console with recorded, redacted evidence (`pnpm e2e`, CI job `e2e` of the same run, report uploaded as an artifact). The live judge read-only run (`pnpm e2e:live`) passed 4/4 against the public site on 2026-11-26 with the viewer-only credential: no write action visible, no non-GET request, audit unchanged (`docs/evidence/browser-2026-11-26/`).
- `make ledger`: upstream reuse accounting (`scripts/reuse_ledger.py`).
- `make audit`: `pip-audit`, `pnpm audit`, secret scan. Last run in CI (run 45831668998 on `e8a1d29`, 2026-11-26, `dependency-audit` and the backend secret scan): passed.

## Repository layout

```text
src/ghosttrace/            control plane (API, worker, ingestion, incidents, diagnosis, rca, reproduction,
                           repair, verification, approval, lab, runner, security, audit, sdk)
src/ghosttrace/_vendor/    vendored LayerTrace code (+ UPSTREAM files with hashes) and the Aegis LangGraph SDK core
rules/ policies/           GhostTrace diagnostic rules (LayerTrace schema) and the tool policy (Aegis format)
apps/web/                  web console (React + TypeScript)
examples/customer-support-agent/   lab target and fault catalogue (not part of the engine)
deploy/                    Dockerfiles, compose files, lab-host files
docs/                      API, ADRs, runbooks, plan, limitations, upstream ledger, showcase, submission
.kiro/                     Kiro specs (17), steering docs (5), and agent hooks (3)
tests/                     backend tests (incl. 143 ported LayerTrace upstream tests)
```

API reference: [docs/api/README.md](docs/api/README.md) (OpenAPI: `docs/api/openapi.json`, live at `/docs`). Public user/judge documentation and the default console UI are in English; internal planning reports under `docs/plan/*.zh-CN.md` and `docs/project-rules.zh-CN.md` are Chinese development records.

## License

Apache-2.0 — see [LICENSE](LICENSE). Includes code from LayerTrace and AI Aegis
(Apache-2.0); attribution in [NOTICE](NOTICE) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
