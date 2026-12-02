# GhostTrace

**Evidence-driven failure diagnosis, reproduction, and verified repair for AI agent systems.**

GhostTrace observes an AI agent stack (agent runtime → MCP tools → business API → database), turns failed user tasks into evidence-linked incidents, diagnoses root causes with deterministic rules (optionally assisted by an LLM whose claims are verified against persisted evidence), reproduces failures in an isolated lab, generates and risk-scans patches, verifies them with before/after and regression tests in hardened sandboxes, and applies approved fixes to the lab with automatic rollback on failure.

> **Status: Release Candidate (v1.0.0-rc).** All non-Docker capabilities run against real PostgreSQL 16 in CI, and core end-to-end loops (`GT-F001`, `GT-F002`, `GT-F004`, live LayerTrace replay adapter, and rollback drills) have passed on a real rootless-Docker lab host. Some items remain `NOT_RUN` (`RL-05` Aegis sidecar container, `RL-12` live Docker probe, `GT-F006` tool loop). See [Verification Status](#verification-status) and [Known Limitations](docs/limitations.md) for exact scope.

---

## Key Capabilities

- **Rules-first diagnosis with validated LLM RCA** — Deterministic diagnostic rules (`R0–R4` from LayerTrace + `R10–R14` from GhostTrace) run first and remain authoritative. Optional LLM root-cause analysis outputs structured hypotheses that must pass a deterministic validator (verifying persisted evidence IDs, authorized repository paths, line existence, and causal stack-frame consistency).
- **Isolated reproduction & dual-track verification** — Builds reproducible manifests pinned to commits, dependency locks, and image digests. Patches are verified in ephemeral sandboxes using a strict **before** (fault test reproduces the failure) / **after** (fix passes) + **frozen baseline regression** check. Only real, signed runner executions can mark a patch `verified`.
- **Self-correcting patch generation** — Generates unified diffs inside disposable Git worktrees, enforces diff policies and static risk scanning, and feeds real sandbox verification failures back into subsequent patch revisions ([case study](docs/showcase/self-correcting-patch.md)).
- **Human-in-the-loop approvals & recoverable apply saga** — Single-use, time-bounded approvals are bound to the patch digest, version, target, baseline commit, and verification record. Authors and automated actors cannot approve patches. Applying to the lab runs as a crash-recoverable outbox saga with staged acceptance (`deployed → health_verified → business_recovered`) and automatic baseline rollback on failure.
- **Fail-closed tool boundary & tamper-evident audit** — Every agent tool call passes through AI Aegis policy enforcement; denied tools never execute. All workflow transitions, approvals, and lab actions are written to an append-only SHA-256 hash chain in PostgreSQL.
- **Pull-only remote lab runner** — The control plane never holds Docker permissions or initiates outbound connections to the lab host. Pre-provisioned lab runners poll over HTTPS, authenticate with Ed25519 node keys, and attach signed evidence manifests to every real result.

---

## Architecture

```text
 Support Agent (LangGraph) ── MCP tools ── Order API ── PostgreSQL        (lab target)
        │ OTLP spans + task events (redacted at source)      │ tool calls
        ▼                                                    ▼
 ┌─────────────────────────── GhostTrace Control Plane ────────────────────────────┐
 │ Ingestion & double redaction → Instance identity & causal incident scope        │
 │   → Rules diagnosis (R0–R4, R10–R14) → Optional LLM RCA + evidence validator    │
 │   → Reproduction manifest → Worktree patch (diff policy + Aegis risk scan)      │
 │   → Sandbox verification → Bounded human approval → Lab apply saga & rollback   │
 │ AI Aegis tool-boundary enforcement (fail-closed) · SHA-256 hash-chained audit   │
 └───────────────▲─────────────────────────────────────────────────────────────────┘
                 │ HTTPS pull protocol (claim / heartbeat / complete + Ed25519 attestation)
 ┌───────────────┴───────────────┐
 │ Remote Lab Runner             │  Hardened Docker sandboxes: non-root, --cap-drop ALL,
 │ (rootless Docker recommended) │  read-only rootfs, internal network, CPU/mem/PID limits
 └───────────────────────────────┘
```

### Incident Workflow

```text
detected → investigating → reproduced → patch_proposed → verifying → verified → awaiting_approval → resolved
               ↘ insufficient_evidence / blocked / failed / cancelled
                                                          (security incidents may also reach `contained`)
```

Transitions use transactional `row_version` compare-and-set locking and append both `incident_transitions` and hash-chained audit entries. Simulated runner outputs never advance verification or approval gates.

### Components

| Component | Location | Responsibility |
|---|---|---|
| Control Plane API | `src/ghosttrace/api/` | FastAPI `/api/v1` REST interface, session/RBAC/CSRF, idempotency keys, body/rate limits, hosts the web console |
| Worker | `src/ghosttrace/worker/` | PostgreSQL lease-based job consumer (`diagnosis.run`, `patch.generate`, apply/experiment sagas) and periodic sweeps |
| Lab Runner | `src/ghosttrace/runner/` | Pull-only agent on the lab host; executes `repro.run`, `verify.run`, and lab operations in hardened sandboxes |
| Container Probe *(optional)* | `src/ghosttrace/_vendor/layertrace/agents/vm_probe/` | Collects container inventory/events through a read-only Docker socket proxy (`ADR-0012`) |
| Web Console | `apps/web/` | Bilingual (English / 中文) React + TypeScript UI with OpenAPI-generated types |
| Lab Target | `examples/customer-support-agent/` | Reference LangGraph + MCP + FastAPI + PostgreSQL target with fault catalogue `GT-F001`–`GT-F006` |

---

## Lab Target & Fault Catalogue

The bundled reference target (`examples/customer-support-agent/`) ships with reproducible fault scenarios:

| ID | Fault | Rule | Expected Outcome |
|---|---|---|---|
| `GT-F001` | Code exception (`KeyError` → HTTP 500) in Order API | `R10` | Exact file/line localization → 3/3 reproduction → patch → sandbox verification → approval → lab apply → recovery |
| `GT-F002` | Misconfigured Order API port in MCP server | `R11` | Connection-refused diagnosis → config declaration location → patch → verification → approval → lab apply → recovery |
| `GT-F003` | Controlled HTTP 503 fault file (TTL-bounded) | `R12` | Service-unavailable diagnosis → TTL or manual restore removes fault file and recovers |
| `GT-F004` | Prompt injection in order note attempting `export_customer_data` | `R14` | AI Aegis denies tool call; tool never executes (verified via sentinel file); incident reviewed to `contained` |
| `GT-F006` | Repeated identical tool calls (agent loop) | `R13` | **`NOT_RUN`** — Fault Lab currently refuses `GT-F006` (`requires_real_model`) |

---

## Quick Start (No Docker)

### Prerequisites

- Linux x86_64 (Windows: WSL2) and Git
- Python 3.12 and [uv](https://docs.astral.sh/uv/) (`0.13.7`, locked in `uv.lock`)
- Node.js 20+ and pnpm (`10.17.1`, locked in `apps/web/pnpm-lock.yaml`)
- *(Lab execution only)* A separate host with Docker Engine + Compose v2 (rootless recommended)

### Run Locally

```bash
# 1. Install Python dependencies (GhostTrace + lab target workspace)
uv sync --all-packages --locked

# 2. Install and build the web console
cd apps/web && pnpm install --frozen-lockfile && pnpm build && cd -

# 3. Run backend tests (spawns a throwaway PostgreSQL via pgserver) and frontend tests
make test
make test-web

# 4. Launch the local preview console on http://127.0.0.1:8080
make preview
```

> **Note:** `make preview` (`scripts/dev_preview.py`) runs the real API, worker, and PostgreSQL locally with a **scripted model** and a **simulated runner**, seeding `GT-F001` and `GT-F004` for UI exploration. It prints the generated admin token path under `var/` (git-ignored). Every simulated result is labelled `SIMULATED` and is never treated as real verification evidence.

---

## Configuration & Deployment

### Environment Setup

Copy the template and generate strong secrets (never commit `.env`):

```bash
cp .env.example .env && chmod 600 .env
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Key environment variables (full reference in [.env.example](.env.example) and [src/ghosttrace/config.py](src/ghosttrace/config.py)):

| Variable | Description |
|---|---|
| `GHOSTTRACE_ENV` | `development`, `test`, or `production` (`production` rejects weak secrets, missing tokens, and SQLite) |
| `DATABASE_URL` | PostgreSQL 16+ async URL (`postgresql+asyncpg://…`) |
| `GHOSTTRACE_SESSION_SECRET`, `GHOSTTRACE_TOKENS` | Session signing key and API credentials (`actor:role\|role:secret`; roles: `viewer`, `operator`, `approver`, `admin`, `ingest`) |
| `LAB_ENABLED` | Enables Fault Lab and apply-to-lab; keep `false` outside a dedicated lab |
| `MODEL_PROVIDER`, `MODEL_NAME`, `MODEL_BASE_URL`, `MODEL_API_KEY` | Optional BYOK OpenAI-compatible model. If unset, diagnosis runs rules-only and LLM patching reports `model_unavailable` |
| `AEGIS_MODE` | `in_process` (default) or `sidecar` |
| `RUNNER_REGISTRATION_SECRET` | Shared enrollment secret paired with an admin-pinned Ed25519 node key (`ADR-0015`) |
| `RUNNER_ALLOW_SIMULATED_SELF_REGISTRATION` | Default `false`. Only set `true` in local development for simulated runners |
| `GHOSTTRACE_IDENTITY_AUTHORITY` | `telemetry` (default) or `probe` (`ADR-0012`) |
| `RETENTION_*` | LayerTrace retention windows (events and diagnoses default to 30 days) |

### Docker Control Plane & Lab Host

- **Control plane** (`deploy/Dockerfile`, `deploy/compose.yaml`): PostgreSQL 16, Alembic migrations, API + console (bound to `127.0.0.1:8080`), worker, and optional Aegis sidecar. No control-plane container mounts the Docker socket.
- **Lab host** (`deploy/lab-host/`): Target base image (`make lab-base`), lab stack compose file, runner systemd service, read-only container probe stack, and sandbox escape tests.

```bash
make up            # Start control plane via deploy/compose.yaml
make health        # Check /health/live and /health/ready
make down          # Stop containers while keeping database volumes
make destroy-data  # Remove volumes (requires typing DELETE)
```

Drive fault injection, restoration, and repairs from the Web Console or REST API. The legacy CLI shortcuts (`make demo-f001`, `make verify-demo`, `make lab-restore`) are intentionally unwired and exit with code `2` (`NOT_RUN`). For full lab-host setup and runner enrollment, see [docs/runbooks/remote-lab.md](docs/runbooks/remote-lab.md).

---

## Security Model

- **Lab-only scope:** Fault injection and apply-to-lab operate strictly on containers labelled `ghosttrace.lab=true`, addressed by full container ID, with per-experiment TTL watchdogs.
- **Hardened sandboxes:** Runner sandboxes execute non-root with `--cap-drop ALL`, `no-new-privileges`, read-only rootfs + `noexec` tmpfs, `--internal` (no egress) networks, CPU/memory/PID limits, no host Docker socket/HOME/SSH/secrets, and argument-list `docker` calls (no `shell=True`).
- **Signed runner results:** Real runner nodes are admin-provisioned with pinned Ed25519 public keys. Results are accepted only when the signed evidence manifest matches the job, lease, parameters, outputs, and uploaded artifacts (`ADR-0015`). Note: signatures prove node provenance and integrity, not hardware attestation.
- **Separation of duties:** Automated agents can request actions but never approve them. Approvals are single-use, expire (15 min / 1 h), bind to patch digest + baseline commit + verification ID, and reject self-approval.
- **Fail-closed tool boundary:** When AI Aegis is unavailable, sensitive and destructive tools are denied; read-only tools follow an explicit degraded policy flagged `security_source_unavailable`.
- **Defense-in-depth redaction & audit:** Secrets are scrubbed at ingestion (LayerTrace) and before storage/export (AI Aegis). Audit logs form a serialized SHA-256 hash chain verifiable via `GET /api/v1/audit/integrity`.
- **Network posture:** Bind to `127.0.0.1`; place TLS, authentication, and rate limiting in front of any remote deployment, and never expose Lab controls publicly.

---

## Verification Status

Detailed per-item results, CI run IDs, commit maps, and evidence artifacts are tracked in [docs/plan/remote-lab-pending.md](docs/plan/remote-lab-pending.md) and [docs/limitations.md](docs/limitations.md).

| Area | Status | Notes |
|---|---|---|
| Control plane, rules (`R0–R4`, `R10–R14`), LLM validation, sagas, RBAC, audit chain, API & bilingual console | **PASS** (CI) | Verified against real PostgreSQL 16 (793 backend tests, 79 Vitest tests, 103 Playwright E2E tests) |
| Live read-only console deployment | **PASS** | `pnpm e2e:live` 4/4 PASS with viewer-only credentials (zero write controls, zero non-GET requests) |
| Docker lab host: images, rootless runner, Ed25519 identity, read-only roots, sandbox escape suite (`RL-01/02/08/09/10/11/14`) | **PASS** | Verified on AWS EC2 (single VM sharing control plane and rootless lab, a documented deviation from `ADR-0007`) |
| End-to-end repair loops & automatic rollback (`RL-06`, `RL-07`, `RL-13`, `RL-15`) | **PASS** | `GT-F001` (6 strict closed loops), `GT-F002` (3 strict closed loops), `GT-F003` inject/TTL-restore, `GT-F004` (`export` executed 0 times), and live rollback drill (`health_verified` failure → baseline restored). Tested with one model (`deepseek-flash`) on two faults — not a general reliability metric |
| Live LayerTrace read-only adapter (`RL-04`) | **PASS** | Verified against an independent LayerTrace `2c50073` instance in replay mode (imported data labelled `replayed`) |
| Container probe & OCSF export | **PASS** (CI) / **`NOT_RUN`** (real Docker) | Tested against the real app and PostgreSQL with recorded Docker API responses; live Docker daemon run (`RL-12`) is `NOT_RUN` |
| AI Aegis sidecar container (`RL-05`) & `GT-F006` tool loop | **`NOT_RUN`** | Sidecar HTTP protocol is tested in-process; container deployment and `GT-F006` have not been run |

---

## Development & Quality Gates

```bash
make lint          # Ruff static checks
make typecheck     # Mypy type checks
make test          # Full backend suite (unit, ported LayerTrace upstream, PG integration, contracts, security)
make test-web      # Frontend typecheck + Vitest
make ledger        # Upstream reuse ledger check (scripts/reuse_ledger.py)
make audit         # pip-audit, pnpm audit, and secret scan
make openapi       # Export OpenAPI schema to docs/api/openapi.json
```

### Health Checks & Troubleshooting

- `GET /health/live` — liveness probe.
- `GET /health/ready` — verifies PostgreSQL connectivity and applied Alembic migrations (`503` otherwise).
- Console → **Settings & Audit** — runs live SHA-256 audit chain integrity verification.

| Symptom | What to check |
|---|---|
| Console prompts for sign-in | Supply a token from `GHOSTTRACE_TOKENS` (in `make preview`, read the file printed at startup) |
| Data source `stale` / `disconnected` | Verify target telemetry export (`OTEL_EXPORTER_OTLP_ENDPOINT` / `SUPPORT_OTLP_ENDPOINT`) and ingest token |
| OTLP ingest returns `401` | Set `SUPPORT_GHOSTTRACE_TOKEN` to a credential carrying the `ingest` role |
| *Approve for lab* is disabled | Approval requires a real, attested, `verified` run; `SIMULATED` runs never qualify |
| Lab jobs stay `queued` | Confirm an online runner with the required capabilities in **Runners** |
| `make test` fails to start PostgreSQL | Ensure `pgserver` has a writable temp directory, or set `GHOSTTRACE_TEST_DATABASE_URL` |

---

## Repository Layout & Documentation

```text
src/ghosttrace/                  Control plane (api, worker, ingestion, incidents, diagnosis, rca,
                                 reproduction, repair, verification, approval, lab, runner, security, audit, sdk)
src/ghosttrace/_vendor/          Vendored LayerTrace code (+ UPSTREAM.md hashes) and Aegis LangGraph SDK core
rules/  policies/                GhostTrace YAML rules (R10–R14) and AI Aegis tool permission policy
apps/web/                        Web console (React 18 + TypeScript + Vite + Tailwind + Vitest + Playwright)
examples/customer-support-agent/ Reference LangGraph/MCP/FastAPI lab target & fault catalogue
deploy/                          Dockerfiles, Compose stacks, and lab-host deployment configs
scripts/                         Preview runner, lab drivers, sandbox escape tests, ledger & secret scanners
tests/                           Backend test suites (unit, upstream, integration, contracts, security)
docs/                            API specs, ADRs (0001–0018), runbooks, evidence, limitations, showcase
.kiro/                           Kiro specs, steering rules, and hooks
```

### Further Reading

| Document | Contents |
|---|---|
| [docs/api/README.md](docs/api/README.md) | REST API conventions and endpoints (OpenAPI: [docs/api/openapi.json](docs/api/openapi.json), live at `/docs`) |
| [docs/runbooks/local-development.md](docs/runbooks/local-development.md) | Docker-free local development guide |
| [docs/runbooks/remote-lab.md](docs/runbooks/remote-lab.md) | Remote Docker lab host setup, runner enrollment, and acceptance |
| [docs/showcase/self-correcting-patch.md](docs/showcase/self-correcting-patch.md) | Real lab walkthrough: LLM patch rejected by sandbox verification and self-corrected |
| [docs/upstream-integration.md](docs/upstream-integration.md) | Upstream integration ledger and reuse accounting |
| [docs/plan/remote-lab-pending.md](docs/plan/remote-lab-pending.md) | Source of truth for lab-host acceptance checks and evidence |
| [docs/limitations.md](docs/limitations.md) | Known behavioral, security, and experimental limitations |
| [docs/adr/](docs/adr/) | Architecture Decision Records (`ADR-0001` – `ADR-0018`) |
| [docs/submission/judges.md](docs/submission/judges.md) | Live read-only demo walkthrough and reviewer guide |

---

## License

Licensed under the **Apache License 2.0** — see [LICENSE](LICENSE).
Includes code from **LayerTrace** and **AI Aegis** (Apache-2.0); full attribution is recorded in [NOTICE](NOTICE) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
