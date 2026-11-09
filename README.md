# GhostTrace

**Evidence-driven failure diagnosis, reproduction and verified repair for AI agents.**

GhostTrace watches an AI agent system (LangGraph agent → MCP tools → business
API → database), turns a failed user task into an incident with linked
evidence, diagnoses it with deterministic rules (optionally assisted by an
LLM whose claims are checked against the evidence), reproduces it in an
isolated lab, proposes a patch, verifies the patch with a before/after test in a
sandbox, and applies it to the lab only after a human approves.

> **Status: development snapshot (2026-11-08).** Everything that can run without
> Docker runs and is tested (see [Status](#status)). Real sandbox execution on
> a Docker lab host has **not been run yet**: those paths are implemented, unit-tested
> at the argument level, and tracked as `NOT_RUN` in
> [docs/plan/remote-lab-pending.md](docs/plan/remote-lab-pending.md). Nothing in
> this repository claims a verified fix from a real sandbox run.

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
| GT-F006 | Agent repeats the same tool call | Rule R13 (needs a real model; BLOCKED) |

## Status

| Area | State | Evidence |
|---|---|---|
| Ingestion, identity, incidents, diagnosis rules, LLM-hypothesis validation, job queue, approvals, audit chain, API, bilingual console (English default, 中文 switch) | Implemented and tested against real PostgreSQL 16 | `pytest` (392 tests), `pnpm test` (23 tests) |
| AI Aegis decisions at the agent's tool boundary (GT-F004) | Tested in-process with the real `ai-aegis` package; denied tools proven not executed by a sentinel file | `examples/customer-support-agent/tests/test_gt_f004_injection.py` |
| GT-F001 up to a rules diagnosis at the faulty line | Tested in-process with the real faulted code from the lab repository | `tests/integration/test_diagnosis.py` |
| Lab-host container probe (vendored LayerTrace `vm_probe`) → GhostTrace: inventory, container exit → task interruption → R0 incident; unresolved-identity confirmation; OCSF export of tool decisions (AI Aegis encoder) | Tested with the real probe code against the real app and PostgreSQL; the Docker Engine API is replaced by recorded responses | `tests/integration/test_probe_ingestion.py`, `test_ocsf_export.py`, `tests/unit/test_probe_socket_proxy.py` |
| Reproduction / verification / lab operations | Workflow tested with a **simulated** runner (results labelled `SIMULATED`, never `verified`) | `tests/integration/test_runner_protocol.py`, `test_approval_and_lab.py` |
| Real Docker sandboxes, lab stack, probe on a Docker host, sandbox escape tests | **NOT_RUN** (no Docker in the development environment) | [docs/plan/remote-lab-pending.md](docs/plan/remote-lab-pending.md) |
| Agent with a real LLM, LLM-generated patches | **BLOCKED** (no model endpoint configured) | same |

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

Not run in the development environment (`NOT_RUN`). Files:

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
steps. From the CLI, `make demo-f001`, `make verify-demo` and `make lab-restore`
exit with code 2 and print `NOT_RUN` until a real lab runner is available — they
never print a pretend success.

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

- Backend: 392 tests (unit, ported LayerTrace upstream tests, integration against real PostgreSQL, API contract, migrations, security).
- Console: 23 tests (Vitest + Testing Library), including dictionary completeness for English and Chinese and the language switch; `pnpm build`.
- `make ledger`: upstream reuse accounting (`scripts/reuse_ledger.py`).
- `make audit`: `pip-audit`, `pnpm audit`, secret scan. Last run (2026-11-08): no known vulnerabilities.

## Repository layout

```text
src/ghosttrace/            control plane (API, worker, ingestion, incidents, diagnosis, rca, reproduction,
                           repair, verification, approval, lab, runner, security, audit, sdk)
src/ghosttrace/_vendor/    vendored LayerTrace code (+ UPSTREAM files with hashes) and the Aegis LangGraph SDK core
rules/ policies/           GhostTrace diagnostic rules (LayerTrace schema) and the tool policy (Aegis format)
apps/web/                  web console (React + TypeScript)
examples/customer-support-agent/   lab target and fault catalogue (not part of the engine)
deploy/                    Dockerfiles, compose files, lab-host files
docs/                      API, ADRs, runbooks, plan, limitations, upstream ledger
tests/                     backend tests
```

API reference: [docs/api/README.md](docs/api/README.md) (OpenAPI: `docs/api/openapi.json`, live at `/docs`).

## License

Apache-2.0 — see [LICENSE](LICENSE). Includes code from LayerTrace and AI Aegis
(Apache-2.0); attribution in [NOTICE](NOTICE) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
