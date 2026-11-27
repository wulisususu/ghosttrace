# Third-Party Notices

GhostTrace is Apache-2.0. This file lists third-party code that is **included
in this repository** or **reused at runtime**, and how each is used. The
authoritative upstream-reuse ledger is [`docs/upstream-integration.md`](docs/upstream-integration.md).

## Upstream projects GhostTrace is built on

| Project | License | Version / commit | How it is used |
|---|---|---|---|
| [LayerTrace](https://github.com/chennaji9/LayerTrace) | Apache-2.0 | `2c500731c4011d1a0d510856ae82956e54cec531` | Vendored and modified source in `src/ghosttrace/_vendor/layertrace/` (diagnosis association, rule loader + schema, evaluators R0–R4, evidence/revision/context services, topology/identity/inventory, ingestion redaction + repository, task projection, incident alerting/recovery, probe spool, workload event emitter, lab executor); schema derived in `src/ghosttrace/db/models.py`; 143 ported upstream tests in `tests/upstream/layertrace/` |
| [AI Aegis](https://github.com/Goodevenin9/ai-aegis) (derived from [SecureVector AI Threat Monitor](https://github.com/Secure-Vector/ai-threat-monitor)) | Apache-2.0 | PyPI `ai-aegis==1.0.3` (= `f95d5b86afdd4be1ecfad9ad57442439eb815098`) | Unmodified dependency called in-process (pre-tool pipeline, immune matcher, tool permission engine, Guardian model, local rule analyzer, skill scanner, security utilities); audit hash chain and JIT approval logic adapted in `src/ghosttrace/audit/` and `src/ghosttrace/approval/` |

## Python runtime dependencies (exact versions in `uv.lock`)

FastAPI (MIT) · Starlette (BSD-3-Clause) · Pydantic / pydantic-settings (MIT) ·
uvicorn (BSD-3-Clause) · SQLAlchemy (MIT) · Alembic (MIT) · asyncpg (Apache-2.0) ·
aiosqlite (MIT) · httpx (BSD-3-Clause) · PyYAML (MIT) · jsonschema (MIT) ·
opentelemetry-proto / -api / -sdk / -exporter-otlp-proto-http (Apache-2.0) ·
protobuf (BSD-3-Clause) · python-multipart (Apache-2.0) ·
LangChain / langchain-core / langchain-openai / LangGraph (MIT, support target only) ·
MCP Python SDK (MIT, support target only)

## Development-only dependencies

pytest (MIT) · pytest-asyncio (Apache-2.0) · ruff (MIT) · mypy (MIT) ·
hypothesis (MPL-2.0) · pgserver (Apache-2.0; bundles PostgreSQL binaries under
the PostgreSQL License) · pip-audit (Apache-2.0)

## Frontend dependencies

Listed with licenses in `apps/web/package.json` / `pnpm-lock.yaml`
(React, Vite, Tailwind CSS, Vitest, Testing Library — all MIT).

Fonts bundled into the console build (self-hosted, no font requests leave the
browser): **Archivo** (Copyright 2020 The Archivo Project Authors) via
`@fontsource-variable/archivo` 5.3.0 and **IBM Plex Mono** (Copyright IBM Corp.)
via `@fontsource/ibm-plex-mono` 5.3.0 — both under the SIL Open Font License 1.1
(license text shipped in each package). Chinese text uses the viewer's system
fonts; no CJK font is bundled.

## Trademarks

LangChain and LangGraph are trademarks of LangChain, Inc. Model Context
Protocol is maintained by its respective owners. Kiro is a trademark of its
owner. References are nominative only; GhostTrace is not affiliated with or
endorsed by these organizations.
