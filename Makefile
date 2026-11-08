# GhostTrace developer commands. Targets that need a real Docker Lab say so and
# exit non-zero instead of pretending to succeed.
SHELL := /bin/bash
PY := .venv/bin/python
UV := .tools/bin/uv
COMPOSE := docker compose --env-file .env -f deploy/compose.yaml

.PHONY: bootstrap sync lint typecheck test test-unit test-upstream test-integration test-security \
        test-web web-build ledger audit openapi preview up down destroy-data health seed-demo demo-f001 \
        demo-f004 verify-demo lab-restore lab-base sandbox-attack-tests

bootstrap:            ## environment check + reversible init (never overwrites .env)
	$(PY) -m ghosttrace.cli bootstrap

sync:
	$(UV) sync --all-packages

lint:
	$(PY) -m ruff check src tests examples scripts

typecheck:
	$(PY) -m mypy src/ghosttrace examples/customer-support-agent/src

test:
	$(PY) -m pytest -q

test-unit:
	$(PY) -m pytest -q tests/unit tests/upstream examples/customer-support-agent/tests

test-upstream:
	$(PY) -m pytest -q tests/upstream

test-integration:
	$(PY) -m pytest -q tests/integration tests/contracts

test-security:        ## security-boundary tests (marker `security`, spread across suites)
	$(PY) -m pytest -q -m security

test-web:
	cd apps/web && pnpm install --frozen-lockfile && pnpm typecheck && pnpm test

web-build:
	cd apps/web && pnpm build

preview:              ## Docker-free local preview (scripted model, simulated runner; not evidence)
	$(PY) scripts/dev_preview.py

ledger:
	$(PY) scripts/reuse_ledger.py --check
	$(PY) scripts/reuse_ledger.py --check --scope core

audit:                ## dependency + secret scans (pip-audit / pnpm audit query public advisory databases)
	@mkdir -p var
	$(UV) export --frozen --all-packages --no-emit-workspace --no-hashes -o var/requirements-audit.txt
	$(PY) -m pip_audit --strict --progress-spinner off --disable-pip --no-deps -r var/requirements-audit.txt
	cd apps/web && pnpm audit --prod
	$(PY) scripts/secret_scan.py

openapi:
	$(PY) -m ghosttrace.cli export-openapi docs/api/openapi.json

# ---- Docker Lab (run on the dedicated lab host, see docs/plan/remote-lab-pending.md)
up:
	$(COMPOSE) up -d --build
down:                 ## keeps the database volume
	$(COMPOSE) down
destroy-data:         ## deletes the GhostTrace database and artifact volumes (asks first)
	@read -r -p "Type DELETE to remove the ghosttrace volumes: " answer && [ "$$answer" = "DELETE" ]
	$(COMPOSE) down --volumes
health:
	$(PY) -m ghosttrace.cli health
seed-demo:
	$(PY) -m support_target.order_api.seed
demo-f001:
	$(PY) -m ghosttrace.cli demo GT-F001
demo-f004:
	$(PY) -m ghosttrace.cli demo GT-F004
verify-demo:
	$(PY) -m ghosttrace.cli verify-demo
lab-restore:
	$(PY) -m ghosttrace.cli lab restore-all

# ---- Lab host only (see docs/runbooks/remote-lab.md)
lab-base:             ## base image for support-target lab images (trusted prepare phase)
	docker build -f deploy/lab-host/Dockerfile.target-base -t ghosttrace-lab/target-base:1 .
sandbox-attack-tests: ## RL-08: escape attempts inside the production sandbox flags
	$(PY) scripts/sandbox_attack_tests.py --execute
