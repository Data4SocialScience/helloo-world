# Commands every task uses (AGENTS.md section 4.3). Later tasks may add to
# these targets but never change their meaning.
#
# Needs a POSIX shell, GNU make, uv and Docker: Linux, macOS, or WSL2 on
# Windows (proposal A8). The queue-volume tests use flock, which Windows lacks.
# The web targets also need Node 24 with npm (proposal section 3.2; the version
# is in web/.nvmrc).
#
# The web targets (web-*, ci-web, run-web) were added by the frontend part of
# T1 (docs/SESSIONS.md section 4). setup-backend and ci-backend group the
# backend targets for CI's backend job; no backend recipe changed.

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
        check-contract check-prod-build check-safety-mutex run-api run-web register-status ci \
        setup-backend ci-backend web-setup web-lint web-typecheck web-test \
        web-build web-api-types web-api-types-check web-browsers \
        web-browser-test web-real-api-test ci-web

help:
	@echo "setup db-up db-down migrate test lint typecheck check-spec"
	@echo "check-contract check-prod-build check-safety-mutex run-api run-web register-status ci"
	@echo "setup-backend ci-backend"
	@echo "web-setup web-lint web-typecheck web-test web-build ci-web"
	@echo "web-api-types web-api-types-check web-browsers web-browser-test"
	@echo "web-real-api-test"

## Install pinned backend and web dependencies
setup: setup-backend web-setup

## Backend: install the exact versions in backend/uv.lock
setup-backend:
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

## Web static checks, tests (jsdom; no network) and the test-version build.
## The plain production build (npm run build:release) refuses to run while
## reviewer copy is a placeholder or a feature is unfinished (SR-18).
web-lint:
	cd $(WEB) && npm run lint

web-typecheck:
	cd $(WEB) && npm run typecheck

web-test:
	cd $(WEB) && npm test

web-build:
	cd $(WEB) && npm run build

## Web: rewrite the types generated from api/openapi.yaml, or fail if the
## committed file no longer matches the contract
web-api-types:
	cd $(WEB) && npm run api-types

web-api-types-check:
	cd $(WEB) && npm run api-types:check

## Web: install the browsers for web-browser-test, at the versions the lock
## file pins. In CI (GitHub sets CI=true) this also installs the system
## libraries WebKit needs; elsewhere, run it once with
## WEB_BROWSER_FLAGS=--with-deps if a browser reports a missing library.
WEB_BROWSER_FLAGS ?= $(if $(CI),--with-deps)

web-browsers:
	cd $(WEB) && npm run browsers:install -- $(WEB_BROWSER_FLAGS)

## Web: accessibility and phone-size tests in Chromium and WebKit (SR-23).
## Builds and serves the app itself, on this machine only.
web-browser-test:
	cd $(WEB) && npm run test:browser

## Web: the screens against the real API and the local test database, in a test
## build (not part of `make ci`). First run setup, web-browsers, db-up and
## migrate. Each run makes the API a new login in the throwaway database, as
## backend/OPERATIONS.md describes: NOINHERIT, a member of app_runtime only.
web-real-api-test:
	@login="parvarish_api_$$(od -An -N4 -tx1 /dev/urandom | tr -d ' \n')"; \
	password="$$(od -An -N24 -tx1 /dev/urandom | tr -d ' \n')"; \
	echo "CREATE ROLE $$login LOGIN NOINHERIT PASSWORD '$$password'; GRANT app_runtime TO $$login;" \
	  | $(COMPOSE) exec -T db psql -q -v ON_ERROR_STOP=1 -U postgres -d parvarish_test; \
	export APP_DATABASE_URL="postgresql://$$login:$$password@127.0.0.1:55432/parvarish_test"; \
	cd $(WEB) && npm run test:real-api

## Register status from committed run records (IR-12)
register-status:
	cd $(BACKEND) && uv run python scripts/register_status.py

## Everything CI runs, in CI's order (proposal section 3.3): the backend
## checks, then the web checks. Locally, run setup, db-up and migrate once
## before `make ci`.
ci: ci-backend ci-web

## CI's backend job (.github/workflows/ci.yml) runs `make setup-backend`,
## `make db-up` and `make migrate`, then this target, then uploads the run
## records and runs `make db-down`.
check-safety-mutex:
	cd $(BACKEND) && uv run python scripts/check_safety_mutex.py

ci-backend: check-safety-mutex check-spec lint typecheck check-contract test check-prod-build

## The Actions job supplies a running, version-matched Playwright server.
## Other callers still install local browsers before running the same suite.
ci-web: web-lint web-typecheck web-api-types-check web-test web-build \
        $(if $(PW_TEST_CONNECT_WS_ENDPOINT),,web-browsers) web-browser-test
