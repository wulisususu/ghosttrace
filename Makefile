# GhostTrace developer commands. Targets that need a real Docker Lab say so and
# exit non-zero instead of pretending to succeed.
PY := .venv/bin/python
UV := .tools/bin/uv
COMPOSE := docker compose --env-file .env -f deploy/compose.yaml

.PHONY: bootstrap sync lint typecheck test test-unit test-upstream test-integration test-security \
        test-web ledger audit openapi up down health seed-demo demo-f001 demo-f004 verify-demo lab-restore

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

test-security:
	$(PY) -m pytest -q tests/security

test-web:
	cd apps/web && pnpm test

ledger:
	$(PY) scripts/reuse_ledger.py

audit:
	$(PY) -m pip_audit --strict --progress-spinner off || true
	$(PY) scripts/secret_scan.py

openapi:
	$(PY) -m ghosttrace.cli export-openapi docs/api/openapi.json

# ---- Docker Lab (run on the dedicated lab host, see docs/plan/remote-lab-pending.md)
up:
	$(COMPOSE) up -d --build
down:
	$(COMPOSE) down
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
