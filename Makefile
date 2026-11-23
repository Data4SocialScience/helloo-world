# Commands every task uses (AGENTS.md section 4.3). Later tasks may add to
# these targets but never change their meaning.
#
# Needs a POSIX shell, GNU make, uv and Docker: Linux, macOS, or WSL2 on
# Windows (proposal A8). The queue-volume tests use flock, which Windows lacks.
# The web targets also need Node 24 with npm (proposal section 3.2; the version
# is in web/.nvmrc).
#
# The web targets (web-*, run-web) were added by the frontend part of T1
# (docs/SESSIONS.md section 4). They leave the backend targets unchanged.

SHELL := /bin/bash
.SHELLFLAGS := -eu -o pipefail -c
.DEFAULT_GOAL := help

BACKEND := backend
WEB := web
COMPOSE := docker compose -f $(BACKEND)/compose.yaml
LOAD_TEST_ENV := set -a && . tests/config/test.env && set +a
LOAD_DB_ENV := set -a && . tests/config/database.env && set +a
LOCAL_QUEUE := $(CURDIR)/.local/queue

.PHONY: help setup db-up db-down migrate test lint typecheck check-spec \
        check-contract check-prod-build run-api run-web register-status ci \
        web-setup web-lint web-typecheck web-test web-build

help:
	@echo "setup db-up db-down migrate test lint typecheck check-spec"
	@echo "check-contract check-prod-build run-api run-web register-status ci"
	@echo "web-setup web-lint web-typecheck web-test web-build"

## Install pinned backend and web dependencies
setup: web-setup
	cd $(BACKEND) && uv sync --locked

## Web: install the exact versions in web/package-lock.json
web-setup:
	cd $(WEB) && npm ci

## Start or stop the local test database (Postgres 17 + pgvector)
db-up:
	$(COMPOSE) up -d --wait db

db-down:
	$(COMPOSE) down

## Apply migrations as the migrator role
migrate:
	cd $(BACKEND) && $(LOAD_DB_ENV) && uv run python scripts/migrate.py

## Deterministic tests; writes run records (IR-12) to run-records/out/
test:
	cd $(BACKEND) && $(LOAD_DB_ENV) && RUN_RECORDS_DIR=$(CURDIR)/run-records/out uv run pytest

## Static checks
lint:
	cd $(BACKEND) && uv run ruff check . && uv run ruff format --check .

typecheck:
	cd $(BACKEND) && uv run mypy

## The specification package checker; must exit 0
check-spec:
	python3 docs/spec/tools/validate_package.py

## api/openapi.yaml is valid OpenAPI
check-contract:
	cd $(BACKEND) && uv run openapi-spec-validator ../api/openapi.yaml

## No test hooks or test code in the production build (IR-04)
check-prod-build:
	cd $(BACKEND) && uv run python scripts/check_prod_build.py

## Run the API locally with the test configuration.
## First run on a new local volume: make run-api ARGS=--accept-queue-volume-reset
run-api:
	mkdir -p $(LOCAL_QUEUE) && chmod 700 $(LOCAL_QUEUE)
	cd $(BACKEND) && $(LOAD_TEST_ENV) && \
	  QUEUE_VOLUME_PATH=$(LOCAL_QUEUE) PORT=8000 BIND_HOST=127.0.0.1 \
	  uv run python -m app $(ARGS)

## Run the web client locally (Vite dev server on 127.0.0.1:5173). The web
## client has no configuration settings yet.
run-web:
	cd $(WEB) && npm run dev

## Web static checks, tests (jsdom; no network) and production build
web-lint:
	cd $(WEB) && npm run lint

web-typecheck:
	cd $(WEB) && npm run typecheck

web-test:
	cd $(WEB) && npm test

web-build:
	cd $(WEB) && npm run build

## Register status from committed run records (IR-12)
register-status:
	cd $(BACKEND) && uv run python scripts/register_status.py

## The checks CI runs, in CI's order. CI (.github/workflows/ci.yml) first runs
## `make setup`, `make db-up` and `make migrate`, then this target, then
## uploads the run records and runs `make db-down`. Locally, run setup, db-up
## and migrate once before `make ci`. The web checks come last (proposal
## section 3.3); CI's web job also runs them on their own, under Node 24.
ci: check-spec lint typecheck check-contract test check-prod-build \
    web-lint web-typecheck web-test web-build
